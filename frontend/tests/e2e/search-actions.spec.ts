import { test, expect, type Page } from './fixtures';
import { openSearch, ownedData, searchField, searchPopup, uniqueName } from './helpers';

/**
 * The search popup's Actions group: commands that run when chosen, found by name or keyword,
 * after the pages and results, and with a question before the one that is hard to take back.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

async function search(page: Page, text: string) {
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill(text);
	await expect(searchPopup(page).getByText('Actions', { exact: true })).toBeVisible();
}

const option = (page: Page, name: RegExp) =>
	searchPopup(page).getByRole('option', { name }).first();

test('"dark mode" finds the dark theme and choosing it changes the theme', async ({ page }) => {
	await search(page, 'dark mode');

	await option(page, /Use the dark theme/).click();

	await expect(searchPopup(page)).toBeHidden();
	await expect(page.locator('html')).toHaveClass(/dark/);
});

test('"light" finds the light theme and puts a dark page back', async ({ page }) => {
	await page.goto('/');
	await page.evaluate(() => localStorage.setItem('theme', 'dark'));
	await page.reload();
	await expect(page.locator('html')).toHaveClass(/dark/);
	await openSearch(page);
	await searchField(page).fill('light');

	await option(page, /Use the light theme/).click();

	await expect(page.locator('html')).not.toHaveClass(/dark/);
});

test('"shortcuts" opens the keyboard shortcuts help', async ({ page }) => {
	await search(page, 'shortcuts');

	await option(page, /Show keyboard shortcuts/).click();

	await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible();
});

test('"add item" opens quick capture', async ({ page }) => {
	await search(page, 'add item');

	await option(page, /Add an item/).click();

	await expect(page.getByRole('dialog', { name: 'Quick capture' })).toBeVisible();
});

test('"add collection" opens the New collection form and leaves a clean address', async ({
	page
}) => {
	await search(page, 'add collection');

	await option(page, /Add a collection/).click();

	await expect(page.getByRole('dialog', { name: 'New collection' })).toBeVisible();
	await expect(page).toHaveURL(/\/collections$/);
});

test('"sign out" asks first, and Cancel keeps the person signed in', async ({ page }) => {
	await search(page, 'sign out');

	await option(page, /Sign out/).click();

	const ask = page.getByRole('dialog', { name: 'Sign out?' });
	await expect(ask).toBeVisible();
	await ask.getByRole('button', { name: 'Cancel' }).click();
	await expect(ask).toBeHidden();
	await expect(page).not.toHaveURL(/\/login/);
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
});

test('"logout", a keyword, finds sign out', async ({ page }) => {
	await search(page, 'logout');

	await expect(option(page, /Sign out/)).toBeVisible();
});

test('an item that matches as well as an action comes first', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Page'));
	const name = uniqueName('Sign out sheet');
	await makeItem(request, name, type.slug);
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill('sign out');
	await expect(option(page, /^Sign out\s*Action/)).toBeVisible();
	// Items come from the server, so they arrive after the actions, which are found at once.
	await expect(option(page, new RegExp(name))).toBeVisible();

	const rows = await searchPopup(page).getByRole('option').allTextContents();
	const itemAt = rows.findIndex((text) => text.includes(name));
	const actionAt = rows.findIndex((text) => /^Sign out\s*Action/.test(text));
	expect(itemAt).toBeGreaterThanOrEqual(0);
	expect(actionAt).toBeGreaterThan(itemAt);
});

test('words that match no action show no Actions group', async ({ page }) => {
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill('zebra crossing');

	await expect(searchPopup(page).getByText('Actions', { exact: true })).toHaveCount(0);
});
