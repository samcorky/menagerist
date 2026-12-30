import { readFile } from 'node:fs/promises';
import type { Download } from '@playwright/test';
import { test, expect } from './fixtures';
import { confirmExport, ownedData, uniqueName } from './helpers';

const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

type File = { version: number; items: { name: string }[]; item_types: { ref: string }[] };

/**
 * Items can be saved as a file that imports again (#558): the ones a person picked, or every
 * one the list shows, with no limit on how many.
 */
test('exports the items picked, and every item a type or a search shows', async ({
	page,
	request
}) => {
	test.setTimeout(120_000);
	const type = await makeItemType(request, uniqueName('Record'));
	const word = uniqueName('Blue').replace(/\W+/g, '');
	const names = [`${word} one`, `${word} two`, `${word} three`];
	for (const name of names) await makeItem(request, name, type.slug);
	await makeItem(request, uniqueName('Other thing'), type.slug);
	const read = async (download: Promise<Download>) => {
		const path = await (await download).path();
		return JSON.parse(await readFile(path, 'utf8')) as File;
	};

	await page.goto('/items');
	await page.getByPlaceholder('Search your items…').fill(word);
	await expect(page.getByRole('link', { name: `${word} one` })).toBeVisible();

	// Every item the search shows.
	let download = page.waitForEvent('download');
	await page.getByRole('button', { name: 'Export these items' }).click();
	await confirmExport(page);
	let body = await read(download);
	expect(body.version).toBe(3);
	expect(body.items.map((i) => i.name).sort()).toEqual([...names].sort());
	expect(body.item_types.map((t) => t.ref)).toEqual([type.id]);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/export-items-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await expect(page.getByRole('button', { name: 'Export these items' })).toBeVisible();
		await page.screenshot({ path: `${shots}/export-items-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// Only the items picked.
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('checkbox', { name: `Select ${word} one` }).check();
	await page.getByRole('checkbox', { name: `Select ${word} two` }).check();
	download = page.waitForEvent('download');
	await page.getByRole('toolbar').getByRole('button', { name: 'Export', exact: true }).click();
	await confirmExport(page);
	body = await read(download);
	expect(body.items.map((i) => i.name).sort()).toEqual([`${word} one`, `${word} two`]);
});
