import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeItem, cleanUp } = ownedData();
const PHOTO = fileURLToPath(new URL('./assets/photo-with-gps.jpg', import.meta.url));

test.afterEach(({ request }) => cleanUp(request));

type Media = { id: string; filename: string; attribute_key: string | null };

async function attach(
	request: APIRequestContext,
	itemId: string,
	file: { name: string; mimeType: string; buffer: Buffer },
	cover = false
) {
	const response = await request.post('/api/v1/media/attachments', {
		multipart: {
			file,
			target_type: 'node',
			target_id: itemId,
			...(cover ? { attribute_key: 'cover' } : {})
		}
	});
	expect(response.status(), await response.text()).toBe(201);
}

const mediaOf = async (request: APIRequestContext, id: string) =>
	(await (await request.get(`/api/v1/nodes/${id}/media`)).json()) as Media[];

/** Where a stored photo says it was taken, or null. */
async function placeOf(request: APIRequestContext, assetId: string) {
	const response = await request.get(`/api/v1/media/${assetId}/location`);
	expect(response.ok(), await response.text()).toBe(true);
	return ((await response.json()) as { location: unknown }).location;
}

/** Pictures and files leave with their items and come back in (#474). */
test('items are exported with their pictures and imported again', async ({ page, request }) => {
	test.setTimeout(120_000);
	const name = uniqueName('Export lamp');
	const lamp = await makeItem(request, name);
	const photo = await readFile(PHOTO);
	await attach(request, lamp.id, { name: 'lamp.jpg', mimeType: 'image/jpeg', buffer: photo }, true);
	await attach(request, lamp.id, {
		name: 'receipt.txt',
		mimeType: 'text/plain',
		buffer: Buffer.from('Bought in 1979.')
	});

	await page.goto(`/items/${lamp.id}`);
	await page.getByRole('button', { name: 'Export', exact: true }).click();
	const dialog = page.getByRole('dialog', { name: 'Export pictures and files too?' });
	await expect(dialog.getByText(/A zip with 2 pictures and files \(.*B\)\./)).toBeVisible();
	await expect(dialog.getByRole('checkbox')).not.toBeChecked();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/export-files-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		// The dialog becomes a sheet; wait for it to finish sliding in.
		await expect.poll(async () => (await dialog.boundingBox())?.width ?? 0).toBeGreaterThan(380);
		await page.waitForTimeout(500);
		await page.screenshot({ path: `${shots}/export-files-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	const saved = page.waitForEvent('download');
	await dialog.getByRole('button', { name: /^With pictures and files/ }).click();
	const download = await saved;
	expect(download.suggestedFilename()).toMatch(/ \d{4}-\d{2}-\d{2}\.zip$/);
	await expect(dialog).toHaveCount(0);
	const buffer = await readFile(await download.path());

	await page.goto('/items/import');
	await page
		.locator('input[type="file"]')
		.setInputFiles({ name: 'lamp.zip', mimeType: 'application/zip', buffer });
	await page.getByRole('button', { name: 'Next' }).click();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page.getByText('Added 1 item, with 2 pictures and files')).toBeVisible({
		timeout: 60_000
	});

	const found = await request.get('/api/v1/nodes', { params: { q: name } });
	const copy = ((await found.json()) as { id: string }[]).find(({ id }) => id !== lamp.id)!;
	const media = await mediaOf(request, copy.id);
	expect(media.map((m) => [m.filename, m.attribute_key])).toEqual([
		['lamp.jpg', 'cover'],
		['receipt.txt', null]
	]);
	// The place the photo was taken stayed behind, and the original still has it.
	expect(await placeOf(request, media[0].id)).toBeNull();
	const [original] = await mediaOf(request, lamp.id);
	expect(await placeOf(request, original.id)).not.toBeNull();
	await request.delete(`/api/v1/nodes/${copy.id}`);
});

test('details only is still one small file', async ({ page, request }) => {
	const lamp = await makeItem(request, uniqueName('Details lamp'));
	await attach(request, lamp.id, {
		name: 'receipt.txt',
		mimeType: 'text/plain',
		buffer: Buffer.from('Bought in 1979.')
	});
	await page.goto(`/items/${lamp.id}`);
	await page.getByRole('button', { name: 'Export', exact: true }).click();
	const saved = page.waitForEvent('download');
	await page.getByRole('button', { name: /^Details only/ }).click();
	const download = await saved;
	expect(download.suggestedFilename()).toMatch(/\.json$/);
	const body = JSON.parse(await readFile(await download.path(), 'utf8')) as {
		items: { name: string }[];
	};
	expect(body.items.map((i) => i.name)).toEqual([lamp.name]);
});

test('closing the dialog stops the zip', async ({ page, request }) => {
	const lamp = await makeItem(request, uniqueName('Stopped lamp'));
	await attach(request, lamp.id, {
		name: 'receipt.txt',
		mimeType: 'text/plain',
		buffer: Buffer.from('Bought in 1979.')
	});
	let release: () => void = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route('**/api/v1/bundles/export/archive', async (route) => {
		await held;
		await route.continue().catch(() => {});
	});
	let downloads = 0;
	page.on('download', () => (downloads += 1));

	await page.goto(`/items/${lamp.id}`);
	const button = page.getByRole('button', { name: 'Export', exact: true });
	await button.click();
	const stopped = page.waitForEvent('requestfailed');
	await page.getByRole('button', { name: /^With pictures and files/ }).click();
	await expect(page.getByText('Preparing the file…')).toBeVisible();
	await page.getByRole('button', { name: 'Cancel' }).click();
	await stopped;
	release();
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(page.getByText("Couldn't export")).toHaveCount(0);
	// Ready to be asked again, and nothing was saved.
	await button.click();
	await expect(page.getByRole('dialog')).toBeVisible();
	expect(downloads).toBe(0);
});
