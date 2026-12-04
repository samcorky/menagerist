import { test, expect, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * How many items are in a collection and how many in none (#1051), on the Collections page and
 * Home. Each figure opens the list it counts, so the two always agree.
 */
const { makeCollection, makeItem, addToCollection, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

async function opensWhatItCounts(page: Page, name: RegExp) {
	const link = page.getByTestId('collection-split').getByRole('link', { name });
	await expect(link).toBeVisible();
	const shown = (await link.innerText()).match(/^([\d,]+)/)?.[1] ?? '';
	expect(shown).not.toBe('');
	await link.click();
	await expect(page).toHaveURL(/\/items\?.*f=/);
	await expect(page.getByText(new RegExp(`^${shown} items?$`))).toBeVisible();
}

test.beforeEach(async ({ request }) => {
	const collection = await makeCollection(request, uniqueName('Split'));
	const kept = await makeItem(request, uniqueName('Split kept'));
	await addToCollection(request, collection.id, [kept.id]);
	await makeItem(request, uniqueName('Split loose'));
});

test('the Collections page counts the items in collections and opens them', async ({ page }) => {
	await page.goto('/collections');
	await opensWhatItCounts(page, /in collections$/);
});

test('the Collections page counts the items in none and opens them', async ({ page }) => {
	await page.goto('/collections');
	await opensWhatItCounts(page, /in none$/);
});

test('Home shows the same split under its item total', async ({ page }) => {
	await page.goto('/');
	await opensWhatItCounts(page, /in none$/);
});
