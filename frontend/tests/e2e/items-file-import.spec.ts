import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { test, expect } from './fixtures';
import { confirmExport, ownedData, uniqueName } from './helpers';
import { storedZip } from './stored-zip';

const PHOTO = fileURLToPath(new URL('./assets/cover-landscape.jpg', import.meta.url));
const sha256 = (data: Buffer) => createHash('sha256').update(data).digest('hex');

const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

/** Items exported as a file come back in from the Items page, with their type (#474). */
test('items exported from the Items page are imported again from it', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Record'));
	const word = uniqueName('Teal').replace(/\W+/g, '');
	for (const n of ['one', 'two']) await makeItem(request, `${word} ${n}`, type.slug);

	await page.goto(`/items?q=${word}`);
	await expect(page.getByRole('link', { name: `${word} two` })).toBeVisible();
	const download = page.waitForEvent('download');
	await page.getByRole('button', { name: 'Export these items' }).click();
	await confirmExport(page);
	const buffer = await readFile(await (await download).path());

	await page.getByRole('button', { name: 'Import items' }).click();
	await expect(page.getByText('Item type', { exact: true })).toBeVisible();
	await page
		.locator('input[type="file"]')
		.setInputFiles({ name: 'records.json', mimeType: 'application/json', buffer });
	// The file names its own types, so there is none to choose and nothing to match.
	await expect(page.getByText('Item type', { exact: true })).toHaveCount(0);
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page.getByRole('region', { name: 'What will be added' })).toContainText('2 items');

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/items-file-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/items-file-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/, { timeout: 60_000 });
	await expect(page.getByText('Added 2 items')).toBeVisible({ timeout: 60_000 });
	const found = await request.get('/api/v1/nodes', { params: { q: word } });
	const nodes = (await found.json()) as { id: string; type: string }[];
	expect(nodes.map((n) => n.type)).toEqual(Array(4).fill(type.slug));
	for (const { id } of nodes) await request.delete(`/api/v1/nodes/${id}`);
});

test('a file that is not from Menagerist says so', async ({ page }) => {
	await page.goto('/items/import');
	await page.locator('input[type="file"]').setInputFiles({
		name: 'other.json',
		mimeType: 'application/json',
		buffer: Buffer.from('{"hello": "there"}')
	});
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page.getByRole('alert')).toHaveText("This isn't a file Menagerist exported.");
	await page.getByRole('button', { name: 'Back' }).click();
	await expect(page.getByRole('button', { name: 'Next' })).toBeVisible();
});

test('a zip brings the pictures and files of its items', async ({ page, request }) => {
	const lamp = uniqueName('Zip lamp');
	const picture = await readFile(PHOTO);
	const note = Buffer.from('Bought in 1979.');
	const file = {
		format: 'menagerist-bundle',
		version: 3,
		presets: [],
		items: [{ ref: 'lamp', name: lamp }]
	};
	const listed = (data: Buffer, content_type: string) => ({
		sha256: sha256(data),
		size: data.length,
		content_type
	});
	const manifest = {
		format: 'menagerist-bundle-files',
		version: 1,
		files: [listed(picture, 'image/jpeg'), listed(note, 'text/plain')],
		attachments: [
			{ sha256: sha256(picture), filename: 'lamp.jpg', item: 'lamp', cover: true },
			{ sha256: sha256(note), filename: 'note.txt', item: 'lamp' }
		]
	};
	const buffer = storedZip({
		'bundle.json': Buffer.from(JSON.stringify(file)),
		'manifest.json': Buffer.from(JSON.stringify(manifest)),
		[`media/${sha256(picture)}`]: picture,
		[`media/${sha256(note)}`]: note
	});

	await page.goto('/items/import');
	await page
		.locator('input[type="file"]')
		.setInputFiles({ name: 'lamp.zip', mimeType: 'application/zip', buffer });
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page.getByText(/Comes with 2 pictures and files \(.*B\)\./)).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/items-zip-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/items-zip-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page.getByText('Added 1 item, with 2 pictures and files')).toBeVisible({
		timeout: 60_000
	});
	await expect(page).toHaveURL(/\/items$/, { timeout: 60_000 });
	const found = await request.get('/api/v1/nodes', { params: { q: lamp } });
	const [{ id }] = (await found.json()) as { id: string }[];
	const media = (await (await request.get(`/api/v1/nodes/${id}/media`)).json()) as {
		filename: string;
		attribute_key: string | null;
	}[];
	expect(media.map((m) => [m.filename, m.attribute_key])).toEqual([
		['lamp.jpg', 'cover'],
		['note.txt', null]
	]);
	await request.delete(`/api/v1/nodes/${id}`);
});

test('leaving straight after Add does not take the import back', async ({ page, request }) => {
	const lamp = uniqueName('Left lamp');
	const file = {
		format: 'menagerist-bundle',
		version: 3,
		presets: [],
		items: [{ ref: 'lamp', name: lamp }]
	};
	let removed = false;
	await page.route('**/api/v1/imports/items/*/bundle/run', async (route) => {
		const response = await route.fetch();
		await page.waitForTimeout(1000);
		await route.fulfill({ response }).catch(() => {});
	});
	await page.route('**/api/v1/imports/items/*', async (route) => {
		if (route.request().method() === 'DELETE') removed = true;
		await route.continue();
	});
	await page.goto('/items/import');
	await page.locator('input[type="file"]').setInputFiles({
		name: 'lamp.json',
		mimeType: 'application/json',
		buffer: Buffer.from(JSON.stringify(file))
	});
	await page.getByRole('button', { name: 'Next' }).click();
	const queued = page.waitForRequest('**/bundle/run');
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await queued;
	await page.getByRole('link', { name: 'Collections', exact: true }).first().click();
	await expect(page).toHaveURL(/\/collections$/);

	let found: { id: string }[] = [];
	await expect
		.poll(
			async () => {
				const response = await request.get('/api/v1/nodes', { params: { q: lamp } });
				found = (await response.json()) as { id: string }[];
				return found.length;
			},
			{ timeout: 60_000 }
		)
		.toBe(1);
	expect(removed).toBe(false);
	await request.delete(`/api/v1/nodes/${found[0].id}`);
});
