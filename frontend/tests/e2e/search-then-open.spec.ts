import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The search box writes itself into the address a moment after typing stops. A result tapped
 * before then must still open, however slowly its page loads.
 */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('a result tapped straight after typing opens, on a slow connection too', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Quick tap'));
	await page.goto('/items');
	const link = page.getByRole('link', { name: item.name }).first();
	await expect(link).toBeVisible();
	// The item page's code now takes longer to arrive than the search box waits.
	await page.route('**/*.js', async (route) => {
		await new Promise((done) => setTimeout(done, 1000));
		await route.continue();
	});

	await page.getByPlaceholder('Search your items…').fill(item.name);
	await link.click();

	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));
});
