import { expect, test } from './fixtures';
import { ownedData } from './helpers';

const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const SHOTS = process.env.SHOTS_DIR;

test('the controls on the connections map leave it clear on a phone', async ({ page, request }) => {
	const word = `touch${Date.now()}`;
	const ids: string[] = [];
	for (const name of ['Alien', 'Blade Runner', 'Ridley Scott', 'Sean Young']) {
		ids.push((await makeItem(request, `${name} ${word}`)).id);
	}
	const shelf = await request.post('/api/v1/collections', { data: { name: `Shelf ${word}` } });
	expect(shelf.ok(), await shelf.text()).toBeTruthy();
	const { id } = await shelf.json();
	const put = await request.put(`/api/v1/collections/${id}/items`, {
		data: { item_ids: ids.slice(0, 3) }
	});
	expect(put.ok(), await put.text()).toBeTruthy();

	// From a collection, only what is in it.
	await page.emulateMedia({ colorScheme: 'dark' });
	await page.goto(`/collections/${id}`);
	await page.getByRole('link', { name: 'See on the connections map' }).click();
	await expect(page.getByText('3 items · 0 connections', { exact: true })).toBeVisible();

	const zoomIn = page.getByRole('button', { name: 'Zoom in' });
	const everything = page.getByRole('button', { name: 'Show everything' });
	const display = page.getByRole('button', { name: 'Display' });
	const find = page.getByRole('combobox', { name: 'Find on the map' });
	for (const button of [zoomIn, page.getByRole('button', { name: 'Zoom out' }), everything]) {
		const box = (await button.boundingBox())!;
		expect([box.width, box.height]).toEqual([44, 44]);
	}
	const above = (await display.boundingBox())!;
	expect((await zoomIn.boundingBox())!.y).toBeGreaterThanOrEqual(above.y + above.height);

	// Nothing drawn shows through them.
	for (const control of [zoomIn, everything, display, find]) {
		const opacity = await control.evaluate((element) => {
			const context = document.createElement('canvas').getContext('2d')!;
			context.fillStyle = getComputedStyle(element).backgroundColor;
			context.fillRect(0, 0, 1, 1);
			return context.getImageData(0, 0, 1, 1).data[3];
		});
		expect(opacity).toBe(255);
	}

	// Back to top does not cover them once the page is scrolled.
	await page.getByRole('list', { name: 'Item types on the map' }).scrollIntoViewIfNeeded();
	await everything.click();
	await page.waitForTimeout(1000);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/controls-phone-dark.png` });
	const top = page.getByTestId('back-to-top');
	if (await top.isVisible()) {
		const [button, back] = [(await everything.boundingBox())!, (await top.boundingBox())!];
		expect(back.y).toBeGreaterThanOrEqual(button.y + button.height);
	}
});
