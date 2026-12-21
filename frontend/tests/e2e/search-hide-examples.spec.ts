import { test, expect, type Page } from './fixtures';
import { ownedData, removeExamplePacks, searchPopup } from './helpers';
import { installViaApi } from './examples-helpers';

/** A person can ask the search popup to leave their example items out. */
const { makeItem, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	// The e2e account is shared: leave its preferences and examples as they were found.
	await request.delete('/api/v1/me/settings/search.hide_examples');
	await cleanUp(request);
	await removeExamplePacks(request);
});

const input = (page: Page) => searchPopup(page).getByPlaceholder('Search everything…');

async function search(page: Page, words: string) {
	// The key is only heard once the page has loaded.
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await page.keyboard.press('/');
	await expect(searchPopup(page)).toBeVisible();
	await input(page).fill(words);
}

test('examples stay out of the search popup once a person has asked, and real matches stay', async ({
	page,
	request
}) => {
	await installViaApi(request, 'music');
	await makeItem(request, 'Night Drive, my own copy');
	const shots = process.env.SHOTS_DIR;
	const popup = searchPopup(page);
	const example = popup.getByRole('option', { name: /^Night Drive\b(?!,)/ });
	const mine = popup.getByRole('option', { name: /Night Drive, my own copy/ });

	// Off by default: both turn up, the example with its badge.
	await page.goto('/');
	await search(page, 'Night Drive');
	await expect(mine).toBeVisible();
	await expect(example.first()).toBeVisible();

	// Ask in Preferences.
	await page.goto('/settings/preferences?section=search');
	const hide = page.getByLabel('Hide example items from search');
	await expect(hide).not.toBeChecked();
	await page.waitForLoadState('networkidle');
	if (shots) await page.screenshot({ path: `${shots}/hide-examples-setting-desktop.png` });
	await hide.click();
	await expect(hide).toBeChecked();
	await page.reload();
	await expect(page.getByLabel('Hide example items from search')).toBeChecked();

	// Now only the person's own item is found.
	await page.goto('/');
	await search(page, 'Night Drive');
	await expect(mine).toBeVisible();
	await expect(example).toHaveCount(0);
	if (shots) await page.screenshot({ path: `${shots}/hide-examples-popup-desktop.png` });

	// The items are still in the library, and on the Items page.
	await page.goto('/items');
	await page.getByPlaceholder('Search your items…').fill('Night Drive');
	await expect(page.getByRole('link', { name: /^Night Drive\b(?!,)/ }).first()).toBeVisible();

	if (shots) {
		await page.setViewportSize({ width: 390, height: 844 });
		await page.goto('/');
		await search(page, 'Night Drive');
		await expect(mine).toBeVisible();
		await page.screenshot({ path: `${shots}/hide-examples-popup-phone.png` });
		await page.goto('/settings/preferences?section=search');
		await expect(page.getByLabel('Hide example items from search')).toBeChecked();
		await page.screenshot({ path: `${shots}/hide-examples-setting-phone.png` });
	}
});
