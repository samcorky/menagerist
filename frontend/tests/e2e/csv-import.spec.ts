import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { listAll, ownedData, uniqueName } from './helpers';

/**
 * Importing a CSV into an item type: choose the file and type, match columns, preview, add.
 * Every test makes its own item type and removes the items it added, as the database is shared.
 */
const { makeItemType, cleanUp } = ownedData();

let prefix = '';
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	for (const node of nodes.filter((n) => prefix && n.name.startsWith(prefix))) {
		await request.delete(`/api/v1/nodes/${node.id}`);
	}
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

const SCHEMA = {
	type: 'object',
	properties: {
		position: { title: 'Position', type: 'string', 'x-menagerist': { kind: 'text' } },
		authenticated: { title: 'Authenticated', type: 'boolean', 'x-menagerist': { kind: 'boolean' } }
	}
};

async function makeType(request: APIRequestContext) {
	const type = await makeItemType(request, uniqueName('Signature'));
	const res = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { attributes_schema: SCHEMA }
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	return type;
}

function csv(rows: string[]): { name: string; mimeType: string; buffer: Buffer } {
	return {
		name: 'signatures.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(['Title,Position,Authenticated', ...rows].join('\n') + '\n')
	};
}

async function chooseFileAndType(page: Page, file: ReturnType<typeof csv>, typeLabel: string) {
	await page.goto('/items/import');
	await page.locator('input[type=file]').setInputFiles(file);
	await page.getByRole('combobox', { name: 'Item type' }).click();
	await page.getByPlaceholder('Search item types…').fill(typeLabel);
	await page.getByRole('option', { name: new RegExp(typeLabel) }).click();
	await page.getByRole('button', { name: 'Next' }).click();
}

test('import a CSV into a type', async ({ page, request }) => {
	const type = await makeType(request);
	prefix = uniqueName('Sig').replace(/\W+/g, '');
	const rows = [`${prefix}A,cover,yes`, `${prefix}B,back,no`];

	await chooseFileAndType(page, csv(rows), type.label);

	// Columns are matched by name to begin with.
	await expect(page.getByLabel('Title')).toHaveValue('name');
	await expect(page.getByLabel('Position')).toHaveValue('position');

	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(page.getByText('Will be added')).toBeVisible();
	await page.getByRole('button', { name: 'Add 2 items' }).click();

	await expect(page).toHaveURL(/\/items$/);
	await expect(page.getByText(`${prefix}A`).first()).toBeVisible();
});

test('a bad value stops the import and names where it is', async ({ page, request }) => {
	const type = await makeType(request);
	prefix = uniqueName('Sig').replace(/\W+/g, '');

	await chooseFileAndType(page, csv([`${prefix}A,cover,yes`, `${prefix}B,back,maybe`]), type.label);
	await page.getByRole('button', { name: 'Preview' }).click();

	await expect(page.getByText(/Row 3, Authenticated/)).toBeVisible();
	await expect(page.getByRole('button', { name: /^Add / })).toHaveCount(0);

	// Leave that column out and the rest can go ahead.
	await page.getByRole('button', { name: 'Back' }).click();
	await page.getByLabel('Authenticated').selectOption({ label: "Don't import" });
	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(page.getByRole('button', { name: 'Add 2 items' })).toBeVisible();
});

test('latitude and longitude columns fill a location field (#923)', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Coin'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					found: {
						title: 'Found at',
						type: 'object',
						properties: {
							lat: { type: 'number', minimum: -90, maximum: 90 },
							lon: { type: 'number', minimum: -180, maximum: 180 }
						},
						required: ['lat', 'lon'],
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	prefix = uniqueName('Coin').replace(/\W+/g, '');
	const file = (rows: string[]) => ({
		name: 'coins.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(['Name,Latitude,Longitude', ...rows].join('\n') + '\n')
	});

	// A pair the wrong way round is named, with its row, rather than guessed at.
	await chooseFileAndType(
		page,
		file([`${prefix}A,51.507222,-0.1275`, `${prefix}B,-122.4,37.7`]),
		type.label
	);
	await expect(page.getByLabel('Latitude')).toHaveValue('found.lat');
	await expect(page.getByLabel('Longitude')).toHaveValue('found.lon');
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/import-places.png` });
	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(page.getByText(/Row 3, Found at: latitude -122.4 is outside/)).toBeVisible();

	await page.goto('/items/import');
	await page.locator('input[type=file]').setInputFiles(file([`${prefix}A,51.507222,-0.1275`]));
	await page.getByRole('combobox', { name: 'Item type' }).click();
	await page.getByPlaceholder('Search item types…').fill(type.label);
	await page.getByRole('option', { name: new RegExp(type.label) }).click();
	await page.getByRole('button', { name: 'Next' }).click();
	await page.getByRole('button', { name: 'Preview' }).click();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const nodes = await listAll<{ name: string; attributes: Record<string, unknown> }>(
		request,
		'/api/v1/nodes'
	);
	expect(nodes.find((n) => n.name === `${prefix}A`)?.attributes.found).toEqual({
		lat: 51.507222,
		lon: -0.1275
	});
});

test('a file the server refuses is explained on the first step', async ({ page, request }) => {
	const type = await makeType(request);
	prefix = uniqueName('Sig').replace(/\W+/g, '');
	const repeated = {
		name: 'repeated.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from('Title,Title\nA,B\n')
	};

	await chooseFileAndType(page, repeated, type.label);

	await expect(page.getByRole('alert')).toContainText(/header/i);
	// The person can choose another file without reloading.
	await page.locator('input[type=file]').setInputFiles(csv([`${prefix}A,cover,yes`]));
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page.getByRole('button', { name: 'Preview' })).toBeVisible();
});

test('an Excel file in Windows-1252 is read and says so', async ({ page, request }) => {
	const type = await makeType(request);
	prefix = uniqueName('Sig').replace(/\W+/g, '');
	// 0xE9 is "é" in Windows-1252 and is not valid UTF-8.
	const excel = {
		name: 'excel.csv',
		mimeType: 'text/csv',
		buffer: Buffer.concat([
			Buffer.from(`Title,Position,Authenticated\n${prefix}Ren`),
			Buffer.from([0xe9]),
			Buffer.from(',cover,yes\n')
		])
	};

	await chooseFileAndType(page, excel, type.label);

	await expect(page.getByText('Read as Windows-1252')).toBeVisible();
	await expect(page.getByText(`${prefix}René`)).toBeVisible();
});

test('Excel date shapes are read, and the day order can be chosen', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Dated'));
	const res = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					when: { title: 'When', type: 'string', 'x-menagerist': { kind: 'partialdate' } }
				}
			}
		}
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	prefix = uniqueName('Dat').replace(/\W+/g, '');
	const file = {
		name: 'dates.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(
			`Title,When\n${prefix}A,Oct-18\n${prefix}B,08/2019\n${prefix}C,03/04/2019\n`
		)
	};

	await chooseFileAndType(page, file, type.label);

	// 03/04/2019 settles nothing, so the page says it is guessing.
	await expect(page.getByLabel('Dates like 03/04/2019')).toHaveValue('day_first');
	await expect(page.getByText('day first is a guess')).toBeVisible();
	await page.getByLabel('Dates like 03/04/2019').selectOption('month_first');

	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(page.getByText('Will be added')).toBeVisible();
	await page.getByRole('button', { name: 'Add 3 items' }).click();
	await expect(page).toHaveURL(/\/items$/);
});

test('a column the type has no field for is kept as each item’s own detail', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Sig').replace(/\W+/g, '');
	const file = {
		name: 'signatures.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(`Title,Copies\n${prefix}A,3\n${prefix}B,\n`)
	};

	await chooseFileAndType(page, file, type.label);
	await page.getByLabel('Copies').selectOption({ label: 'Keep as an extra detail' });
	// The kind is guessed from the column's values.
	await expect(page.getByLabel('Kind')).toHaveValue('number');
	await page.getByLabel('Detail name').fill('Copies signed');

	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(page.getByText('Copies signed (Number)')).toBeVisible();
	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const nodes = (await (await request.get(`/api/v1/nodes?q=${prefix}`)).json()) as {
		name: string;
		attributes: Record<string, unknown>;
		extra_schema: { properties: Record<string, { title: string }> } | null;
	}[];
	const byName = Object.fromEntries(nodes.map((n) => [n.name, n]));
	expect(byName[`${prefix}A`].attributes.copies_signed).toBe(3);
	expect(byName[`${prefix}A`].extra_schema?.properties.copies_signed.title).toBe('Copies signed');
	// An empty cell leaves the detail off that item.
	expect(byName[`${prefix}B`].extra_schema).toBeNull();
});

test('a kept column named after a detail the items already have joins it', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Sig').replace(/\W+/g, '');
	const existing = await request.post('/api/v1/nodes', {
		data: {
			name: `${prefix}Old`,
			type: type.slug,
			attributes: { signed: true },
			extra_schema: {
				type: 'object',
				properties: {
					signed: { title: 'Signed', type: 'boolean', 'x-menagerist': { kind: 'boolean' } }
				}
			}
		}
	});
	expect(existing.ok(), await existing.text()).toBeTruthy();
	const file = {
		name: 'signatures.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(`Title,Signed
${prefix}A,no
`)
	};

	await chooseFileAndType(page, file, type.label);
	await page.getByLabel('Signed').selectOption({ label: 'Keep as an extra detail' });
	await expect(page.getByText('Joins the Signed detail already on 1 item')).toBeVisible();
	await expect(page.getByLabel('Kind')).toHaveValue('boolean');
	await page.getByRole('button', { name: 'Preview' }).click();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const fields = await (await request.get(`/api/v1/nodes/fields?type=${type.slug}`)).json();
	expect(fields).toEqual([expect.objectContaining({ key: 'signed', count: 2 })]);
});

function keyed(rows: string[]): { name: string; mimeType: string; buffer: Buffer } {
	return {
		name: 'autographs.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(['ID,Title,Position', ...rows].join('\n') + '\n')
	};
}

async function matchKeyedByID(page: Page) {
	await page.getByLabel('ID', { exact: true }).selectOption({ label: 'Keep as an extra detail' });
	await page.getByLabel('Recognise rows already imported by').selectOption({ label: 'ID' });
	await page.getByRole('button', { name: 'Preview' }).click();
}

test('a re-import keyed by ID adds only new rows and keeps deletions', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Auto').replace(/\W+/g, '');
	const first = [`5,${prefix} Prowse,cover`, `30,${prefix} Astley,back`];

	await chooseFileAndType(page, keyed(first), type.label);
	await matchKeyedByID(page);
	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/);

	// The sheet grows by a row: only that one is new.
	await chooseFileAndType(page, keyed([...first, `31,${prefix} Astley again,back`]), type.label);
	await matchKeyedByID(page);
	await expect(page.getByText(`${prefix} Prowse · Already imported.`)).toBeVisible();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);

	// A row deleted after importing stays out until it is brought back.
	const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	const prowse = nodes.find((n) => n.name === `${prefix} Prowse`)!;
	expect((await request.delete(`/api/v1/nodes/${prowse.id}`)).ok()).toBeTruthy();

	await chooseFileAndType(page, keyed([...first, `31,${prefix} Astley again,back`]), type.label);
	await matchKeyedByID(page);
	const deleted = page.getByRole('region', { name: 'Deleted after importing' });
	await expect(deleted.getByText(`${prefix} Prowse`)).toBeVisible();
	await expect(page.getByText('You already have everything here.')).toBeVisible();

	await deleted.getByRole('checkbox', { name: `${prefix} Prowse` }).click();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);
	await expect(page.getByText(`${prefix} Prowse`).first()).toBeVisible();
});

async function shot(page: Page, file: string) {
	const dir = process.env.SHOTS_DIR;
	if (dir) await page.screenshot({ path: `${dir}/${file}.png` });
}

test('a re-import updates what the file changed and keeps what you edited', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Auto').replace(/\W+/g, '');
	await chooseFileAndType(page, keyed([`5,${prefix} Prowse,cover`]), type.label);
	await matchKeyedByID(page);
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);

	// You rename the item; the file then changes both its title and its position.
	const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	const mine = nodes.find((n) => n.name === `${prefix} Prowse`)!;
	expect(
		(await request.patch(`/api/v1/nodes/${mine.id}`, { data: { name: `${prefix} Mine` } })).ok()
	).toBeTruthy();

	await chooseFileAndType(page, keyed([`5,${prefix} Prowse renamed,back`]), type.label);
	await matchKeyedByID(page);
	const updating = page.getByRole('region', { name: 'What will be updated' });
	await expect(updating.getByText('Takes from the file: Position')).toBeVisible();
	await expect(updating.getByText(/Keeps your Name/)).toBeVisible();
	await shot(page, 'reimport-update-desktop');
	await page.setViewportSize({ width: 390, height: 844 });
	await shot(page, 'reimport-update-phone');
	await page.getByRole('button', { name: 'Update 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const after = await (await request.get(`/api/v1/nodes/${mine.id}`)).json();
	expect(after.name).toBe(`${prefix} Mine`);
	expect(after.attributes.position).toBe('back');
});

test('a whole-source re-import lists what the file no longer has and deletes nothing', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Gone').replace(/\W+/g, '');
	await chooseFileAndType(
		page,
		keyed([`5,${prefix} Prowse,cover`, `6,${prefix} Hamill,back`]),
		type.label
	);
	await matchKeyedByID(page);
	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/);

	await chooseFileAndType(page, keyed([`5,${prefix} Prowse,cover`]), type.label);
	await matchKeyedByID(page);
	await expect(page.getByRole('region', { name: 'No longer in the file' })).toHaveCount(0);
	await page.getByLabel('This file is everything in the source').check();

	const gone = page.getByRole('region', { name: 'No longer in the file' });
	await expect(gone.getByText(`${prefix} Hamill`)).toBeVisible();
	await shot(page, 'reimport-missing-desktop');
	await page.setViewportSize({ width: 390, height: 844 });
	await shot(page, 'reimport-missing-phone');
	const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	expect(nodes.filter((n) => n.name.startsWith(prefix))).toHaveLength(2);
});

test('an item the file no longer has is deleted only when ticked, and can be restored', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Drop').replace(/\W+/g, '');
	await chooseFileAndType(
		page,
		keyed([`5,${prefix} Prowse,cover`, `6,${prefix} Hamill,back`]),
		type.label
	);
	await matchKeyedByID(page);
	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/);

	await chooseFileAndType(page, keyed([`5,${prefix} Prowse,cover`]), type.label);
	await matchKeyedByID(page);
	await page.getByLabel('This file is everything in the source').check();
	const gone = page.getByRole('region', { name: 'No longer in the file' });
	await expect(page.getByRole('button', { name: /^(Add|Update|Delete)/ })).toHaveCount(0);

	await gone.getByLabel(`${prefix} Hamill`).check();
	await expect(gone.getByText(/Recently deleted/)).toBeVisible();
	await shot(page, 'reimport-delete-desktop');
	await page.setViewportSize({ width: 390, height: 844 });
	await shot(page, 'reimport-delete-phone');
	await page.getByRole('button', { name: 'Delete 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const live = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	expect(live.filter((n) => n.name.startsWith(prefix)).map((n) => n.name)).toEqual([
		`${prefix} Prowse`
	]);
	const trash = await listAll<{ name: string }>(request, '/api/v1/nodes/deleted');
	expect(trash.map((n) => n.name)).toContain(`${prefix} Hamill`);
});

type Edge = { id: string; source_id: string; target_id: string };

test('a column connects rows to items by name, once, and deletions stay deleted', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	const event = await makeItemType(request, uniqueName('Event'));
	prefix = uniqueName('Got').replace(/\W+/g, '');
	const label = `Got at ${prefix}`;
	const made = await request.post('/api/v1/edge-types', {
		data: { slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'), label, directional: true }
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);
	const sheet = (rows: string[]) => ({
		name: 'autographs.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(['ID,Title,Position,Where', ...rows].join('\n') + '\n')
	});
	const first = [
		`5,${prefix} Prowse,cover,${prefix} eBay`,
		`30,${prefix} Astley,back,${prefix} eBay `
	];
	const connectWhere = async () => {
		await page.getByLabel('ID', { exact: true }).selectOption({ label: 'Keep as an extra detail' });
		await page
			.getByLabel('Where', { exact: true })
			.selectOption({ label: 'Connect to an item by name' });
		await page.getByLabel('Connection type').selectOption({ label });
		await page.getByRole('combobox', { name: "The other item's type for Where" }).click();
		await page.getByPlaceholder('Search item types…').fill(event.label);
		await page.getByRole('option', { name: new RegExp(event.label) }).click();
		await page.getByLabel('Recognise rows already imported by').selectOption({ label: 'ID' });
		await page.getByRole('button', { name: 'Preview' }).click();
	};
	const nodes = async () => listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	const edgesOf = async (id: string) =>
		(await (await request.get(`/api/v1/edges?node_id=${id}`)).json()) as Edge[];

	// Two rows name the same place, one with a trailing space: one event is made.
	await chooseFileAndType(page, sheet(first), type.label);
	await connectWhere();
	await expect(
		page.getByText(`New items from connected columns, with just their names: ${prefix} eBay.`)
	).toBeVisible();
	await page.getByRole('button', { name: 'Add 3 items' }).click();
	await expect(page).toHaveURL(/\/items$/);
	const all = await nodes();
	const ebay = all.filter((n) => n.name.toLowerCase() === `${prefix} ebay`.toLowerCase());
	expect(ebay.map((n) => n.name)).toEqual([`${prefix} eBay`]);
	expect(await edgesOf(ebay[0].id)).toHaveLength(2);

	// One connection deleted stays deleted; the new row's connection is made.
	const prowse = all.find((n) => n.name === `${prefix} Prowse`)!;
	const gone = (await edgesOf(ebay[0].id)).find((e) => e.source_id === prowse.id)!;
	expect((await request.delete(`/api/v1/edges/${gone.id}`)).ok()).toBeTruthy();

	await chooseFileAndType(
		page,
		sheet([...first, `31,${prefix} Astley again,back,${prefix} ebay`]),
		type.label
	);
	await connectWhere();
	const deleted = page.getByRole('region', { name: 'Deleted after importing' });
	await expect(deleted.getByText(`${prefix} Prowse to ${prefix} eBay`)).toBeVisible();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page).toHaveURL(/\/items$/);
	const after = await edgesOf(ebay[0].id);
	expect(after).toHaveLength(2);
	expect(after.some((e) => e.source_id === prowse.id)).toBe(false);
});

/** Writes screenshots when SHOTS_DIR is set (manual review and the pull request only). */
test('screenshots: waiting, adding and a failed import', async ({ page, request }) => {
	const dir = process.env.SHOTS_DIR;
	test.skip(!dir, 'screenshots only');
	await page.setViewportSize({ width: 1100, height: 800 });
	// The bar would otherwise be caught part-way through filling.
	await page.emulateMedia({ reducedMotion: 'reduce' });
	const type = await makeType(request);
	prefix = uniqueName('Shot').replace(/\W+/g, '');
	const rows = Array.from({ length: 40 }, (_, i) => `${prefix}${i},cover,yes`);

	// The worker finishes a small file at once, so the states in between are held here.
	const phases = (check: 'running' | 'done', add: 'waiting' | 'running') => [
		{ key: 'read', label: 'Reading the file', state: 'done', done: 1, total: 1, unit: 'count' },
		{ key: 'check', label: 'Checking rows', state: check, done: 40, total: 40, unit: 'count' },
		{ key: 'add', label: 'Adding items', state: add, done: 18, total: 40, unit: 'count' }
	];
	let held: Record<string, unknown> = { status: 'queued', ahead: 2 };
	await page.route(/\/api\/v1\/imports\/items\/[^/]+$/, async (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		const real = await route.fetch();
		await route.fulfill({ response: real, json: { ...(await real.json()), ...held } });
	});

	await chooseFileAndType(page, csv(rows), type.label);
	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(page.getByText('Will be added')).toBeVisible();
	await page.screenshot({ path: `${dir}/csv-preview.png` });

	await page.getByRole('button', { name: 'Add 40 items' }).click();
	await expect(page.getByText('Waiting for 2 other imports to finish first')).toBeVisible();
	await page.screenshot({ path: `${dir}/csv-waiting.png` });

	held = {
		status: 'running',
		ahead: 0,
		progress: { phases: phases('done', 'running'), message: null, percent: 62, outcome: 'running' }
	};
	await expect(page.getByText('(18 of 40)')).toBeVisible();
	await page.screenshot({ path: `${dir}/csv-adding.png` });

	held = {
		status: 'failed',
		failure: 'This import stopped because the server restarted. Run it again.'
	};
	await expect(page.getByText("The items couldn't be added")).toBeVisible();
	await page.screenshot({ path: `${dir}/csv-failed.png` });
});

test('leaving straight after Add does not take a CSV back', async ({ page, request }) => {
	const type = await makeType(request);
	prefix = uniqueName('Left').replace(/\W+/g, '');
	let removed = false;
	await page.route('**/api/v1/imports/items/*/run', async (route) => {
		const response = await route.fetch();
		await page.waitForTimeout(1000);
		await route.fulfill({ response }).catch(() => {});
	});
	await page.route('**/api/v1/imports/items/*', async (route) => {
		if (route.request().method() === 'DELETE') removed = true;
		await route.continue();
	});
	await chooseFileAndType(page, csv([`${prefix}A,cover,yes`]), type.label);
	await page.getByRole('button', { name: 'Preview' }).click();
	const queued = page.waitForRequest('**/run');
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await queued;
	await page.getByRole('link', { name: 'Collections', exact: true }).first().click();
	await expect(page).toHaveURL(/\/collections$/);
	await expect
		.poll(
			async () => {
				const nodes = await listAll<{ name: string }>(request, '/api/v1/nodes');
				return nodes.filter((n) => n.name.startsWith(prefix)).length;
			},
			{ timeout: 60_000 }
		)
		.toBe(1);
	expect(removed).toBe(false);
});

test('a row with the name of an item you have says so, and can be left out (#701)', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Same').replace(/\W+/g, '');
	const had = await request.post('/api/v1/nodes', {
		data: { name: `${prefix} alien`, type: type.slug }
	});
	expect(had.ok(), await had.text()).toBeTruthy();
	const hadId = ((await had.json()) as { id: string }).id;

	await chooseFileAndType(
		page,
		csv([`${prefix} Alien,cover,yes`, `${prefix} Heat,back,no`, `${prefix} ALIEN,back,no`]),
		type.label
	);
	await page.getByRole('button', { name: 'Preview' }).click();

	const names = page.getByRole('region', { name: 'Names you already have' });
	await expect(names.getByRole('checkbox')).toHaveCount(2);
	await expect(names.getByRole('link', { name: `${prefix} alien` }).first()).toHaveAttribute(
		'href',
		`/items/${hadId}`
	);
	await expect(page.getByRole('button', { name: 'Add 3 items' })).toBeVisible();
	if (process.env.SHOTS_DIR) {
		await page.waitForTimeout(500);
		await shot(page, 'namesakes-desktop');
		await page.setViewportSize({ width: 390, height: 844 });
		await names.scrollIntoViewIfNeeded();
		await page.waitForTimeout(500);
		await shot(page, 'namesakes-phone');
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// One left out, then all, then all back, then the first left out again.
	await names.getByRole('checkbox', { name: `Leave out ${prefix} Alien`, exact: true }).click();
	await expect(page.getByRole('button', { name: 'Add 2 items' })).toBeVisible();
	await names.getByRole('button', { name: 'Leave all 2 out' }).click();
	await expect(page.getByRole('button', { name: 'Add 1 item' })).toBeVisible();
	await expect(names.getByRole('checkbox', { checked: true })).toHaveCount(2);
	await names.getByRole('button', { name: 'Add them all' }).click();
	await expect(page.getByRole('button', { name: 'Add 3 items' })).toBeVisible();
	await names.getByRole('checkbox', { name: `Leave out ${prefix} Alien`, exact: true }).click();
	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const nodes = await listAll<{ name: string }>(request, '/api/v1/nodes');
	expect(
		nodes
			.map((n) => n.name)
			.filter((n) => n.startsWith(prefix))
			.sort()
	).toEqual([`${prefix} ALIEN`, `${prefix} Heat`, `${prefix} alien`]);
});
