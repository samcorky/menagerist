import { test, expect, type Page } from './fixtures';

/**
 * The Sources page (#990): searching outward at the turned-on sources, the best few of each kind
 * with "See all" for a kind that has more, and one kind on its own as a list that loads more as it
 * is scrolled. The sources are answered by the mocks here, so the test needs no outside service.
 */

const providers = [
	{
		key: 'tmdb',
		label: 'TMDB',
		needs_api_key: true,
		attribution: 'This product uses the TMDB API but is not endorsed or certified by TMDB.',
		website: 'https://www.themoviedb.org',
		kinds: [
			{ key: 'movie', label: 'Films' },
			{ key: 'person', label: 'People' }
		]
	}
];

const film = (n: number, items: string[] = []) => ({
	external_id: String(n),
	title: `Star Trek ${n}`,
	details: [String(1978 + n)],
	image_url: null,
	url: null,
	item_ids: items
});

const OWNED = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20';

async function mock(page: Page, asked: unknown[] = []) {
	await page.route('**/api/v1/enrichment/providers', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/lookup', (route) => {
		asked.push(route.request().postDataJSON());
		return route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					type_ids: [],
					failure: null,
					has_more: true,
					records: [film(1, [OWNED]), film(2), film(3), film(4), film(5)]
				},
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'person',
					kind_label: 'People',
					type_ids: [],
					failure: null,
					has_more: false,
					records: []
				}
			]
		});
	});
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/search', (route) => {
		const { cursor } = route.request().postDataJSON() as { cursor?: string };
		const first = Array.from({ length: 20 }, (_, n) => film(n + 1));
		const second = Array.from({ length: 3 }, (_, n) => film(n + 21));
		return route.fulfill({
			json: cursor
				? { items: second, next_cursor: null, type_ids: [] }
				: { items: first, next_cursor: 'next', type_ids: [] }
		});
	});
}

test('every kind is searched, a record you have opens, and See all lists the rest', async ({
	page
}) => {
	const asked: unknown[] = [];
	await mock(page, asked);
	await page.goto('/sources');

	await page.getByRole('searchbox', { name: 'Search your sources' }).fill('star trek');
	await page.getByRole('button', { name: 'Search', exact: true }).click();

	await expect(page).toHaveURL(/\/sources\?q=star\+trek$/);
	// Every kind of every source is asked, not only those an item type uses.
	await expect
		.poll(() => asked.at(-1))
		.toEqual({
			text: 'star trek',
			kinds: [
				{ provider: 'tmdb', kind: 'movie' },
				{ provider: 'tmdb', kind: 'person' }
			]
		});
	const films = page.getByRole('region', { name: 'Films · TMDB' });
	await expect(films.getByRole('button', { name: 'Open Star Trek 1' })).toBeVisible();
	await expect(page.getByRole('region', { name: 'People · TMDB' })).toContainText('Nothing found.');
	await expect(page.getByText(/not endorsed or certified by TMDB/)).toBeVisible();

	await films.getByRole('button', { name: 'See all Films at TMDB' }).click();

	await expect(page).toHaveURL(/\/sources\?q=star\+trek&kind=tmdb%3Amovie$/);
	await expect(
		page.getByRole('navigation', { name: 'Kinds of record' }).getByRole('button', {
			name: /Films/
		})
	).toHaveAttribute('aria-current', 'page');
	const list = page.getByRole('region', { name: 'Films · TMDB' });
	await expect(list.getByText('Star Trek 20')).toBeVisible();
	// Scrolling to the foot loads the next page, and the end says so.
	await list.getByText('Star Trek 20').scrollIntoViewIfNeeded();
	await expect(list.getByText('Star Trek 23')).toBeVisible();
	await expect(page.getByText(/23 records/).first()).toBeVisible();
});

test('All goes back to every kind, and Back returns to the words searched', async ({ page }) => {
	await mock(page);
	await page.goto('/sources?q=star%20trek&kind=tmdb%3Amovie');
	await expect(page.getByText('Star Trek 20')).toBeVisible();

	await page.getByRole('button', { name: 'All', exact: true }).click();

	await expect(page).toHaveURL(/\/sources\?q=star\+trek$/);
	await expect(page.getByRole('button', { name: 'See all Films at TMDB' })).toBeVisible();
	await page.goBack();
	await expect(page.getByRole('searchbox', { name: 'Search your sources' })).toHaveValue(
		'star trek'
	);
});

test('the sidebar offers Sources only while a source is turned on', async ({ page }) => {
	await page.goto('/');
	const sidebar = page
		.getByRole('navigation')
		.filter({ has: page.getByRole('link', { name: 'Explore' }) });
	await expect(sidebar.getByRole('link', { name: 'Explore' })).toBeVisible();
	await expect(sidebar.getByRole('link', { name: 'Sources' })).toHaveCount(0);

	await mock(page);
	await page.reload();

	await sidebar.getByRole('link', { name: 'Sources' }).click();
	await expect(page.getByRole('heading', { name: 'Sources', level: 1 })).toBeVisible();
});

test('with no source turned on, the page says how to turn one on', async ({ page }) => {
	await page.goto('/sources');

	await expect(page.getByText('No sources are turned on')).toBeVisible();
	await page.getByRole('link', { name: 'Open the source settings' }).click();
	await expect(page).toHaveURL(/\/settings\/server\?section=enrichment-sources/);
});
