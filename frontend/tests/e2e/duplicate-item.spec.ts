import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { coverOf, mediaOf, setOwnCover } from './examples-helpers';
import { ownedData, uniqueName } from './helpers';

/** Duplicating an item makes a new item with its own history; extras are opt-in. */
const { makeItem, makeCollection, addToCollection, cleanUp } = ownedData();
const typeUrls: string[] = [];

let copyIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of copyIds) await request.delete(`/api/v1/nodes/${id}`);
	copyIds = [];
	await cleanUp(request);
	for (const url of typeUrls.splice(0)) await request.delete(url);
});

/** A signature item, and a person type it could be copied as. */
async function signatureAndPerson(request: APIRequestContext) {
	const stamp = uniqueName('Dup').replace(/\W+/g, '').slice(-9);
	const made = async (url: string, data: unknown) => {
		const res = await request.post(url, { data });
		expect(res.status(), await res.text()).toBe(201);
		const body = (await res.json()) as { id: string; slug: string; label: string };
		typeUrls.push(`${url}/${body.id}`);
		return body;
	};
	const text = (title: string) => ({ type: 'string', title, 'x-menagerist': { kind: 'text' } });
	const signature = await made('/api/v1/node-types', {
		slug: `signature-${stamp}`,
		label: `Signature ${stamp}`,
		attributes_schema: { type: 'object', properties: { born: text('Born'), ink: text('Ink') } }
	});
	const person = await made('/api/v1/node-types', {
		slug: `person-${stamp}`,
		label: `Person ${stamp}`,
		attributes_schema: { type: 'object', properties: { born: text('Born') } }
	});
	const by = await made('/api/v1/edge-types', {
		slug: `signed-by-${stamp}`,
		label: `Signed by ${stamp}`,
		source_types: [signature.slug],
		target_types: [person.slug]
	});
	const res = await request.post('/api/v1/nodes', {
		data: {
			name: `Keanu Reeves ${stamp}`,
			type: signature.slug,
			attributes: { born: 'Beirut', ink: 'Silver' }
		}
	});
	const item = (await res.json()) as { id: string; name: string };
	copyIds.push(item.id);
	return { signature, person, by, item };
}

async function openAs(page: Page, itemId: string, type: string) {
	await page.goto(`/items/${itemId}`);
	await page.getByRole('button', { name: 'Duplicate' }).click();
	const dialog = page.getByRole('dialog', { name: 'Duplicate item' });
	await dialog.getByLabel('Item type').selectOption({ label: type });
	return dialog;
}

/** Submits the open dialog and waits for the copy's page; returns the copy's id. */
async function submitAndOpenCopy(page: Page, name: string): Promise<string> {
	const from = new URL(page.url()).pathname;
	await page
		.getByRole('dialog', { name: 'Duplicate item' })
		.getByRole('button', { name: 'Duplicate' })
		.click();
	await page.waitForURL((url) => url.pathname !== from);
	await expect(page.getByText(name).first()).toBeVisible();
	const id = new URL(page.url()).pathname.split('/').pop()!;
	copyIds.push(id);
	return id;
}

async function duplicate(page: Page, name: string, untick: string[] = []) {
	await page.getByRole('button', { name: 'Duplicate' }).click();
	const dialog = page.getByRole('dialog', { name: 'Duplicate item' });
	await dialog.getByLabel('Name').fill(name);
	for (const label of untick) await dialog.getByLabel(label).uncheck();
	return submitAndOpenCopy(page, name);
}

const inCollection = async (request: APIRequestContext, collectionId: string) => {
	const res = await request.get(`/api/v1/nodes?collection=${collectionId}`);
	return ((await res.json()) as { id: string }[]).map((item) => item.id);
};

test('the dialog offers a copy name and starts with only collections ticked', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Original'));

	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Duplicate' }).click();

	const dialog = page.getByRole('dialog', { name: 'Duplicate item' });
	await expect(dialog.getByLabel('Name')).toHaveValue(`Copy of ${item.name}`);
	await expect(dialog.getByLabel('Connections')).not.toBeChecked();
	await expect(dialog.getByLabel('Photos and files')).not.toBeChecked();
	await expect(dialog.getByLabel('Cover image')).not.toBeChecked();
	await expect(dialog.getByLabel('Collections')).toBeChecked();
});

test('a copy keeps the details and joins the same collections', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Original'));
	const patch = await request.patch(`/api/v1/nodes/${item.id}`, {
		data: { description: 'Worth a second copy', tags: ['series'] }
	});
	expect(patch.ok()).toBeTruthy();
	const shelf = await makeCollection(request, uniqueName('Shelf'));
	await addToCollection(request, shelf.id, [item.id]);

	await page.goto(`/items/${item.id}`);
	const copyName = uniqueName('Variant');
	const copyId = await duplicate(page, copyName);

	expect(copyId).not.toBe(item.id);
	await expect(page.getByText('Worth a second copy')).toBeVisible();
	const copy = (await (await request.get(`/api/v1/nodes/${copyId}`)).json()) as {
		tags: string[];
	};
	expect(copy.tags).toEqual(['series']);
	expect(await inCollection(request, shelf.id)).toEqual(expect.arrayContaining([item.id, copyId]));
});

test('unticking collections leaves the copy off the shelf', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Original'));
	const shelf = await makeCollection(request, uniqueName('Shelf'));
	await addToCollection(request, shelf.id, [item.id]);

	await page.goto(`/items/${item.id}`);
	const copyId = await duplicate(page, uniqueName('Loner'), ['Collections']);

	expect(await inCollection(request, shelf.id)).toEqual([item.id]);
	expect(await inCollection(request, shelf.id)).not.toContain(copyId);
});

test('connections are copied only when ticked', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Original'));
	const other = await makeItem(request, uniqueName('Other'));
	const edge = await request.post('/api/v1/edges', {
		data: { source_id: item.id, target_id: other.id, type: 'related-to' }
	});
	expect(edge.status()).toBe(201);

	await page.goto(`/items/${item.id}`);
	const plain = await duplicate(page, uniqueName('Plain'));
	let edges = (await (await request.get(`/api/v1/edges?node_id=${plain}`)).json()) as unknown[];
	expect(edges).toHaveLength(0);

	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Duplicate' }).click();
	const dialog = page.getByRole('dialog', { name: 'Duplicate item' });
	const linkedName = uniqueName('Linked');
	await dialog.getByLabel('Name').fill(linkedName);
	await dialog.getByLabel('Connections').check();
	const linked = await submitAndOpenCopy(page, linkedName);
	edges = (await (await request.get(`/api/v1/edges?node_id=${linked}`)).json()) as unknown[];
	expect(edges).toHaveLength(1);
});

test('a copied cover is its own file: deleting it leaves the original', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Original'));
	await setOwnCover(request, item.id);
	const original = await coverOf(request, item.id);
	expect(original).toBeTruthy();

	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Duplicate' }).click();
	const dialog = page.getByRole('dialog', { name: 'Duplicate item' });
	const copyName = uniqueName('With cover');
	await dialog.getByLabel('Name').fill(copyName);
	await dialog.getByLabel('Cover image').check();
	const copyId = await submitAndOpenCopy(page, copyName);

	const copied = await coverOf(request, copyId);
	expect(copied).toBeTruthy();
	expect(copied!.id).not.toBe(original!.id);
	expect((await request.get(`/api/v1/media/${copied!.id}/content`)).status()).toBe(200);
	expect(await mediaOf(request, copyId)).toHaveLength(1);

	expect((await request.delete(`/api/v1/media/${copied!.id}`)).ok()).toBeTruthy();
	expect((await request.get(`/api/v1/media/${original!.id}/content`)).status()).toBe(200);
	expect(await coverOf(request, item.id)).toBeTruthy();
});

test('an item is duplicated as another type and connected to the original (#1151)', async ({
	page,
	request
}) => {
	const { person, by, item } = await signatureAndPerson(request);

	const dialog = await openAs(page, item.id, person.label);
	// The name is kept, collections start unticked, and what has nowhere to go is named.
	await expect(dialog.getByLabel('Name')).toHaveValue(item.name);
	await expect(dialog.getByLabel('Collections')).not.toBeChecked();
	await expect(dialog.getByText('Left behind: Ink')).toBeVisible();
	await expect(dialog.getByLabel('Copy those too')).not.toBeChecked();
	await dialog.getByLabel('Connect to the original').selectOption({ label: by.label });
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/retype-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${shots}/retype-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	const copyId = await submitAndOpenCopy(page, item.name);

	const copy = await (await request.get(`/api/v1/nodes/${copyId}`)).json();
	expect(copy).toMatchObject({ type: person.slug, attributes: { born: 'Beirut' } });
	expect(copy.attributes).not.toHaveProperty('ink');
	const edges = (await (await request.get(`/api/v1/edges?node_id=${copyId}`)).json()) as {
		source_id: string;
		target_id: string;
		type: string;
	}[];
	expect(edges).toEqual([
		expect.objectContaining({ source_id: item.id, target_id: copyId, type: by.slug })
	]);
});

test('duplicating as a type with sources says what you have and looks for the copy', async ({
	page,
	request
}) => {
	const { person, item } = await signatureAndPerson(request);
	const existing = await makeItem(request, item.name, person.slug);
	// The server is answered by the page, so no source is needed.
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'wikidata',
					provider_label: 'Wikidata',
					kind: 'person',
					kind_label: 'People',
					link: null,
					attribution: null,
					website: null,
					gave: [],
					search_hint: null
				}
			]
		})
	);
	await page.route('**/enrichment/items/*/search', (route) =>
		route.fulfill({ json: { records: [], has_more: false } })
	);

	const dialog = await openAs(page, item.id, person.label);
	await expect(
		dialog.getByText(`You already have a ${person.label} called “${existing.name}”`)
	).toBeVisible();
	await dialog.getByLabel('Copy those too').check();
	const copyId = await submitAndOpenCopy(page, item.name);

	const find = page.getByRole('dialog', { name: `Find “${item.name}” at your sources` });
	await expect(find).toBeVisible();
	await expect(find.getByText('Connect item')).toHaveCount(0);
	const copy = await (await request.get(`/api/v1/nodes/${copyId}`)).json();
	expect(copy.attributes).toMatchObject({ born: 'Beirut', ink: 'Silver' });
});
