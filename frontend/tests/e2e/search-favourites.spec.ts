import { test, expect } from './fixtures';
import { ownedData, searchPopup, uniqueName } from './helpers';

/** A favourite collection or item comes before an equal match that is not one (#1567). */
const { makeCollection, makeItem, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

test('a favourite comes first among equal matches in the search popup', async ({
	page,
	request
}) => {
	const word = uniqueName('Zebra').replace(/[^a-z0-9]/gi, '');
	// Equal matches are otherwise ordered by title, so the ordinary ones come first without ranking.
	await makeCollection(request, `${word} ordinary shelf`);
	const likedShelf = await makeCollection(request, `${word} starred shelf`);
	await makeItem(request, `${word} ordinary item`);
	const likedItem = await makeItem(request, `${word} starred item`);
	const star = await request.patch(`/api/v1/collections/${likedShelf.id}`, {
		data: { favourite: true }
	});
	expect(star.ok()).toBe(true);
	const starItem = await request.patch(`/api/v1/nodes/${likedItem.id}`, {
		data: { favourite: true }
	});
	expect(starItem.ok()).toBe(true);

	await page.goto('/');
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await page.keyboard.press('/');
	const popup = searchPopup(page);
	await expect(popup).toBeVisible();
	await popup.getByPlaceholder('Search everything…').fill(word);

	const options = popup.getByRole('option');
	await expect(options.filter({ hasText: 'starred item' })).toBeVisible();
	const names = (await options.allInnerTexts()).map((text) => text.split('\n')[0]);
	const at = (name: string) => names.findIndex((n) => n.includes(name));
	expect(at('starred item')).toBeGreaterThanOrEqual(0);
	expect(at('starred item')).toBeLessThan(at('ordinary item'));
	expect(at('starred shelf')).toBeGreaterThanOrEqual(0);
	expect(at('starred shelf')).toBeLessThan(at('ordinary shelf'));

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/rank-favourites-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await page.goto('/');
		await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
		await page.keyboard.press('/');
		await expect(popup).toBeVisible();
		await popup.getByPlaceholder('Search everything…').fill(word);
		await expect(options.filter({ hasText: 'starred item' })).toBeVisible();
		await page.screenshot({ path: `${shots}/rank-favourites-phone.png` });
	}
});
