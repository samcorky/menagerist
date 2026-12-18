import { test, expect } from './fixtures';
import { openSearch, searchField, searchPopup } from './helpers';

/**
 * The search popup stays with a person's own things. While a source is turned on, one row hands
 * the words to the Sources page, which looks for them at the sources.
 */
const providers = [
	{
		key: 'tmdb',
		label: 'TMDB',
		needs_api_key: true,
		attribution: null,
		website: null,
		kinds: [{ key: 'movie', label: 'Films' }]
	}
];

test('the row opens the Sources page with the words typed', async ({ page }) => {
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
	const asked: string[] = [];
	await page.route('**/api/v1/enrichment/lookup', (route) => {
		asked.push(route.request().url());
		return route.fulfill({ json: [] });
	});
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill('star trek');

	await searchPopup(page)
		.getByRole('option', { name: 'Search your sources for “star trek”' })
		.click();

	await expect(page).toHaveURL(/\/sources\?q=star\+trek$/);
	await expect(page.getByRole('searchbox', { name: 'Search your sources' })).toHaveValue(
		'star trek'
	);
	await expect(searchPopup(page)).toHaveCount(0);
});

test('the popup asks no source by itself', async ({ page }) => {
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
	const asked: string[] = [];
	await page.route('**/api/v1/enrichment/**', (route) => {
		// Which sources are on, and the count of what runs left to do, are not a source asked.
		const url = route.request().url();
		if (!url.endsWith('/enrichment/sources') && !url.includes('/enrichment/runs')) asked.push(url);
		return route.fallback();
	});
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill('star trek');

	await expect(searchPopup(page).getByRole('option', { name: /See all results/ })).toBeVisible();
	expect(asked).toEqual([]);
});

test('the row is not offered when no source is turned on', async ({ page }) => {
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: [] }));
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill('star trek');

	await expect(searchPopup(page).getByRole('option', { name: /See all results/ })).toBeVisible();
	await expect(searchPopup(page).getByRole('option', { name: /your sources/ })).toHaveCount(0);
});
