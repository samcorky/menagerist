import { expect, test } from './fixtures';
import { ownedData } from './helpers';

const { makeItem, makeCollection, addToCollection, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const SHOTS = process.env.SHOTS_DIR;

test('the controls on the connections map leave it clear on a phone', async ({ page, request }) => {
	const word = `touch${Date.now()}`;
	const ids: string[] = [];
	for (const name of ['Alien', 'Blade Runner', 'Ridley Scott', 'Sean Young']) {
		ids.push((await makeItem(request, `${name} ${word}`)).id);
	}
	const { id } = await makeCollection(request, `Shelf ${word}`);
	await addToCollection(request, id, ids.slice(0, 3));

	// From a collection, only what is in it.
	await page.emulateMedia({ colorScheme: 'dark' });
	await page.goto(`/collections/${id}`);
	await page.getByRole('link', { name: 'Connections map' }).click();
	await expect(page.getByText('3 items · 0 connections', { exact: true })).toBeVisible();

	const zoomIn = page.getByRole('button', { name: 'Zoom in' });
	const everything = page.getByRole('button', { name: 'Show everything' });
	const display = page.getByRole('button', { name: 'Display' });
	const find = page.getByRole('combobox', { name: 'Find on the map' });
	expect((await find.boundingBox())!.height).toBe(44);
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

	// Back to top, which comes once the page is scrolled down, does not cover them.
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/controls-phone-dark.png` });
	await page.locator('#main-scroll').evaluate((scroller) => {
		scroller.scrollTop = scroller.scrollHeight;
	});
	const top = page.getByTestId('back-to-top');
	await expect(top).toBeVisible();
	const [button, back] = [(await everything.boundingBox())!, (await top.boundingBox())!];
	expect(back.y).toBeGreaterThanOrEqual(button.y + button.height);
});
