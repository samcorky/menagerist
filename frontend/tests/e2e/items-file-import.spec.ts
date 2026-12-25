import { readFile } from 'node:fs/promises';
import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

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
	await expect(page).toHaveURL(/\/items$/);
	await expect(page.getByText('Added 2 items')).toBeVisible();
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
	await expect(page.getByRole('alert')).toHaveText("This isn't a file Menagerist exported");
	await page.getByRole('button', { name: 'Back' }).click();
	await expect(page.getByRole('button', { name: 'Next' })).toBeVisible();
});

test('a lost answer does not offer to add the file again', async ({ page }) => {
	const file = {
		format: 'menagerist-bundle',
		version: 3,
		presets: [],
		items: [{ ref: 'lamp', name: uniqueName('Lost lamp') }]
	};
	await page.route('**/api/v1/bundles/import', (route) => route.abort());
	await page.goto('/items/import');
	await page.locator('input[type="file"]').setInputFiles({
		name: 'lamp.json',
		mimeType: 'application/json',
		buffer: Buffer.from(JSON.stringify(file))
	});
	await page.getByRole('button', { name: 'Next' }).click();
	await page.getByRole('button', { name: 'Add 1 item' }).click();
	await expect(page.getByRole('alert')).toContainText('may or may not have finished');
	await expect(page.getByRole('button', { name: /^Add/ })).toHaveCount(0);
});
