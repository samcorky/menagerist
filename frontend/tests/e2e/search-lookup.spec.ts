import { test, expect, type Page } from './fixtures';
import { openSearch, ownedData, searchField, searchPopup, uniqueName } from './helpers';

/**
 * The search popup's lookup at the person's sources: a row that asks them, the records each kind
 * brings back with the one action each gets, and kinds the person can tick. The sources are
 * answered by the mocks here, so the test needs no outside service.
 */
const { makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

const films = {
	provider: 'tmdb',
	provider_label: 'TMDB',
	kind: 'movie',
	kind_label: 'Films',
	type_ids: [],
	failure: null,
	records: [
		{
			external_id: '199',
			title: 'Star Trek: Generations',
			details: ['1994', '118 minutes'],
			image_url: null,
			url: 'https://www.themoviedb.org/movie/199',
			item_ids: []
		}
	]
};
const collections = {
	provider: 'tmdb',
	provider_label: 'TMDB',
	kind: 'collection',
	kind_label: 'Film collections',
	type_ids: [],
	failure: null,
	records: [
		{
			external_id: '151',
			title: 'Star Trek: The Next Generation Collection',
			details: ['4 films'],
			image_url: null,
			url: null,
			item_ids: []
		}
	]
};
const providers = [
	{
		key: 'tmdb',
		label: 'TMDB',
		needs_api_key: true,
		attribution: 'This product uses the TMDB API but is not endorsed or certified by TMDB.',
		website: 'https://www.themoviedb.org',
		kinds: [
			{ key: 'movie', label: 'Films' },
			{ key: 'collection', label: 'Film collections' }
		]
	}
];

async function mock(page: Page, requests: unknown[]) {
	await page.route('**/api/v1/enrichment/providers', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/lookup', (route) => {
		const body = route.request().postDataJSON();
		requests.push(body);
		const only = body.kinds as { kind: string }[] | undefined;
		const groups = only
			? [films, collections].filter((g) => only.some((k) => k.kind === g.kind))
			: [films];
		return route.fulfill({ json: groups });
	});
}

async function lookUp(page: Page, text: string) {
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill(text);
	await searchPopup(page)
		.getByRole('option', { name: new RegExp(`Look up “${text}” at your sources`) })
		.click();
}

test('looking up shows the records of each kind, with the credit the source asks for', async ({
	page
}) => {
	const requests: unknown[] = [];
	await mock(page, requests);

	await lookUp(page, 'star trek');

	const section = searchPopup(page).getByTestId('lookup');
	await expect(section.getByRole('heading', { name: 'Films · TMDB' })).toBeVisible();
	await expect(section.getByText('Star Trek: Generations')).toBeVisible();
	await expect(section.getByText(/not endorsed or certified by TMDB/)).toBeVisible();
	// The first lookup names no kinds, so the server asks those the person's types use.
	expect(requests).toEqual([{ text: 'star trek' }]);
});

test('a record no type can take is for looking at, and links to its source', async ({ page }) => {
	await mock(page, []);

	await lookUp(page, 'star trek');

	const section = searchPopup(page).getByTestId('lookup');
	await expect(section.getByText(/None of your item types takes these yet/)).toBeVisible();
	await expect(
		section.getByRole('link', { name: /Open Star Trek: Generations at TMDB/ })
	).toHaveAttribute('href', 'https://www.themoviedb.org/movie/199');
	await expect(section.getByRole('button', { name: /^Add / })).toHaveCount(0);
});

test('ticking a kind asks again for exactly the kinds ticked', async ({ page }) => {
	const requests: unknown[] = [];
	await mock(page, requests);
	await lookUp(page, 'star trek');
	const section = searchPopup(page).getByTestId('lookup');
	await expect(section.getByText('Star Trek: Generations')).toBeVisible();

	await section.getByRole('button', { name: /Film collections/ }).click();

	await expect(section.getByText('Star Trek: The Next Generation Collection')).toBeVisible();
	expect(requests.at(-1)).toEqual({
		text: 'star trek',
		kinds: [
			{ provider: 'tmdb', kind: 'movie' },
			{ provider: 'tmdb', kind: 'collection' }
		]
	});
});

test("back returns to the popup's own results", async ({ page }) => {
	await mock(page, []);
	await lookUp(page, 'star trek');

	await searchPopup(page).getByRole('button', { name: 'Back to results' }).click();

	await expect(searchPopup(page).getByTestId('lookup')).toHaveCount(0);
	await expect(searchPopup(page).getByRole('option', { name: /at your sources/ })).toBeVisible();
});

test('the row is not offered when no source is turned on', async ({ page }) => {
	await page.route('**/api/v1/enrichment/providers', (route) => route.fulfill({ json: [] }));
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill('star trek');

	await expect(searchPopup(page).getByRole('option', { name: /See all results/ })).toBeVisible();
	await expect(searchPopup(page).getByRole('option', { name: /at your sources/ })).toHaveCount(0);
});

test('adding a record makes an item of the type, matches it and opens it for review', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	await mock(page, []);
	await page.route('**/api/v1/enrichment/lookup', (route) =>
		route.fulfill({ json: [{ ...films, type_ids: [type.id] }] })
	);
	const made: unknown[] = [];
	await page.route('**/api/v1/nodes', (route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		made.push(route.request().postDataJSON());
		return route.fulfill({ status: 201, json: { id: 'made-1', name: 'Star Trek: Generations' } });
	});
	await page.route('**/api/v1/nodes/made-1/**', (route) =>
		route.fulfill({
			json: { external_id: '199', kind: 'movie', fetched_at: '2026-12-01T00:00:00Z' }
		})
	);

	await lookUp(page, 'star trek');
	await searchPopup(page)
		.getByRole('button', { name: new RegExp(`Add Star Trek: Generations as ${type.label}`) })
		.click();

	await expect(page).toHaveURL(/\/items\/made-1\?enrich=tmdb$/);
	expect(made).toEqual([{ name: 'Star Trek: Generations', type: type.slug }]);
});

test('a record already matched to an item opens that item', async ({ page }) => {
	await mock(page, []);
	await page.route('**/api/v1/enrichment/lookup', (route) =>
		route.fulfill({
			json: [{ ...films, records: [{ ...films.records[0], item_ids: ['item-9'] }] }]
		})
	);

	await lookUp(page, 'star trek');
	await searchPopup(page).getByRole('button', { name: 'Open Star Trek: Generations' }).click();

	await expect(page).toHaveURL(/\/items\/item-9$/);
});
