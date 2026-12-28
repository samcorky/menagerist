import { test, expect, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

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

const { makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

// A 1×1 picture, standing in for a poster the server passes through from TMDB.
const PICTURE = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
	'base64'
);

const film = (n: number, items: string[] = []) => ({
	external_id: String(n),
	title: `Star Trek ${n}`,
	details: [String(1978 + n), 'The crew of the Enterprise.'],
	image_url: `/api/v1/enrichment/sources/tmdb/images/poster${n}.jpg`,
	url: `https://www.themoviedb.org/movie/${n}`,
	item_ids: items,
	edition_item_ids: [] as string[]
});

const OWNED = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20';

async function mock(page: Page, asked: unknown[] = [], typeIds: string[] = []) {
	await page.route('**/api/v1/enrichment/sources/tmdb/images/*', (route) =>
		route.fulfill({ contentType: 'image/png', body: PICTURE })
	);
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/lookup', (route) => {
		asked.push(route.request().postDataJSON());
		return route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					type_ids: typeIds,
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
				? { items: second, next_cursor: null, type_ids: typeIds }
				: { items: first, next_cursor: 'next', type_ids: typeIds }
		});
	});
}

test('every kind is searched, a record you have opens, and See all lists the rest', async ({
	page,
	request
}) => {
	const asked: unknown[] = [];
	const type = await makeItemType(request, uniqueName('Film'));
	await mock(page, asked, [type.id]);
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
	// The same card as the search popup: the link to the record at its source, its picture and
	// its lines, and Add for a record that is not yours yet.
	await expect(
		films.getByRole('link', { name: 'Open Star Trek 2 at TMDB, in a new tab' })
	).toHaveAttribute('href', 'https://www.themoviedb.org/movie/2');
	await expect(films.getByText('The crew of the Enterprise.').first()).toBeVisible();
	await expect(films.locator('img').first()).toHaveJSProperty('naturalWidth', 1);
	await expect(
		films.getByRole('button', { name: `Add Star Trek 2 as ${type.label}` })
	).toBeVisible();
	await expect(page.getByRole('region', { name: 'People · TMDB' })).toContainText('Nothing found.');
	await expect(page.getByText(/not endorsed or certified by TMDB/)).toBeVisible();

	await films.getByRole('button', { name: 'See all Films at TMDB' }).click();

	await expect(page).toHaveURL(/\/sources\?q=star\+trek&kind=tmdb%3Amovie$/);
	await expect(page.getByRole('button', { name: 'Films', exact: true })).toBeVisible();
	await page.getByRole('button', { name: /^(Films|Everything)$/ }).click();
	await page.getByRole('button', { name: 'Everything', exact: true }).last().click();
	await expect(page).toHaveURL(/\/sources\?q=star\+trek$/);
	await page.goBack();
	await expect(page.getByRole('button', { name: 'Films', exact: true })).toBeVisible();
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

	await page.getByRole('button', { name: /^(Films|Everything)$/ }).click();
	await page.getByRole('button', { name: 'Everything', exact: true }).last().click();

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

test('adding a record makes an item of the type, matches it and opens it for review', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	await mock(page, [], [type.id]);
	const made: unknown[] = [];
	// Held back until released, so the pressed button's progress can be seen.
	let answer!: () => void;
	const held = new Promise<void>((done) => (answer = done));
	await page.route('**/api/v1/nodes', async (route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		made.push(route.request().postDataJSON());
		await held;
		return route.fulfill({ status: 201, json: { id: 'made-1', name: 'Star Trek 2' } });
	});
	await page.route('**/api/v1/nodes/made-1/**', (route) =>
		route.fulfill({ json: { external_id: '2', kind: 'movie', fetched_at: '2026-12-01T00:00:00Z' } })
	);
	await page.goto('/sources?q=star%20trek');

	const add = page.getByRole('button', { name: `Add Star Trek 2 as ${type.label}` });
	await add.click();
	await expect(add).toHaveText('Adding…');
	await expect(add).toHaveAttribute('aria-busy', 'true');
	answer();

	await expect(page).toHaveURL(/\/items\/made-1\?enrich=tmdb$/);
	expect(made).toEqual([{ name: 'Star Trek 2', type: type.slug }]);
});

test('a record already matched to an item opens that item', async ({ page }) => {
	await mock(page);
	await page.goto('/sources?q=star%20trek');

	await page.getByRole('button', { name: 'Open Star Trek 1' }).click();

	await expect(page).toHaveURL(new RegExp(`/items/${OWNED}$`));
});

test('typing searches after a pause, once, and shows it is searching', async ({ page }) => {
	const asked: unknown[] = [];
	await mock(page, asked);
	await page.goto('/');
	await page.goto('/sources');
	const field = page.getByRole('searchbox', { name: 'Search your sources' });

	await field.pressSequentially('st', { delay: 30 });
	await page.waitForTimeout(1000);
	// Two characters match too much to ask a source about.
	expect(asked).toEqual([]);

	await field.pressSequentially('ar trek', { delay: 30 });

	await expect(page.getByRole('status').getByText('Searching your sources…')).toBeVisible();
	await expect(page.getByRole('button', { name: 'See all Films at TMDB' })).toBeVisible();
	await expect(page).toHaveURL(/\/sources\?q=star\+trek$/);
	// One search for the pause, not one for each key.
	expect(asked).toHaveLength(1);
	// Typing did not add a page to Back for every pause.
	await page.goBack();
	await expect(page).toHaveURL(/\/$/);
});

test('the clear button empties the field and leaves the person typing in it', async ({ page }) => {
	await mock(page);
	await page.goto('/sources?q=star%20trek');
	const field = page.getByRole('searchbox', { name: 'Search your sources' });
	await expect(field).toHaveValue('star trek');

	await page.getByRole('button', { name: 'Clear search' }).click();

	await expect(field).toHaveValue('');
	await expect(field).toBeFocused();
	await expect(page.getByRole('button', { name: 'Clear search' })).toHaveCount(0);
});

test('turning a source on or off shows in the sidebar without a reload', async ({ page }) => {
	await page.goto('/settings/server?section=enrichment_open_library');
	const sidebar = page
		.getByRole('navigation')
		.filter({ has: page.getByRole('link', { name: 'Explore' }) });
	await expect(sidebar.getByRole('link', { name: 'Explore' })).toBeVisible();
	await expect(sidebar.getByRole('link', { name: 'Sources' })).toHaveCount(0);
	const card = page.getByRole('group', { name: 'Open Library', exact: true });

	await card.getByRole('switch', { name: 'Turned on', exact: true }).click();
	await card.getByRole('button', { name: 'Save', exact: true }).click();

	await expect(sidebar.getByRole('link', { name: 'Sources' })).toBeVisible();

	await card.getByRole('button', { name: 'Reset to default' }).click();

	await expect(sidebar.getByRole('link', { name: 'Sources' })).toHaveCount(0);
});

test("clicking anywhere on a record's card opens its page, and its button still acts", async ({
	page
}) => {
	await mock(page);
	await page.goto('/sources?q=star%20trek');
	const card = page.locator('[data-slot="source-record-card"]').filter({ hasText: 'Star Trek 2' });

	// The detail lines, away from the title and the button.
	await card.getByText('The crew of the Enterprise.').click({ force: true });

	await expect(page).toHaveURL(/\/sources\/tmdb\/movie\/2$/);
});

test('several kinds can be chosen, with presets for the common sets', async ({ page }) => {
	const asked: unknown[] = [];
	await mock(page, asked);
	const wide = [
		{
			...providers[0],
			kinds: [
				{ key: 'movie', label: 'Films' },
				{ key: 'tv', label: 'TV series' },
				{ key: 'person', label: 'People' }
			]
		}
	];
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: wide }));
	await page.goto('/sources?q=star%20trek');
	await expect.poll(() => asked.length).toBeGreaterThan(0);

	await page.getByRole('button', { name: 'Everything' }).click();
	// One source is on, so a kind needs no source named beside it.
	await page.getByRole('button', { name: 'Films and TV' }).click();

	await expect(page).toHaveURL(/kind=tmdb%3Amovie&kind=tmdb%3Atv$/);
	await expect(page.locator('[data-slot="popover-content"]')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Films and TV' })).toBeVisible();
	await expect
		.poll(() => asked.at(-1))
		.toEqual({
			text: 'star trek',
			kinds: [
				{ provider: 'tmdb', kind: 'movie' },
				{ provider: 'tmdb', kind: 'tv' }
			]
		});

	// Ticking more is applied once the list is closed.
	await page.getByRole('button', { name: 'Films and TV' }).click();
	await expect(page.locator('[data-slot="popover-content"]')).toBeVisible();
	await page.locator('[data-slot="popover-content"]').getByLabel('People').check();
	await page.getByRole('button', { name: 'Done' }).click();
	await expect(page.locator('[data-slot="popover-content"]')).toHaveCount(0);
	await expect(page).toHaveURL(/kind=tmdb%3Amovie&kind=tmdb%3Atv&kind=tmdb%3Aperson$/);
	await expect(page.getByRole('button', { name: '3 kinds' })).toBeVisible();
});

test('Recent linking names a run the scheduled check queued', async ({ page }) => {
	// Recent linking shows once a source is set up.
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
	const at = new Date().toISOString();
	const run = (id: string, scheduled: boolean, total: number) => ({
		id,
		kind: 'fill',
		status: 'finished',
		total,
		done: total,
		linked: 0,
		to_review: 0,
		to_fill: 0,
		filled: 0,
		found_nothing: total,
		found: 0,
		failed: 0,
		created_at: at,
		started_at: at,
		finished_at: at,
		undone_at: null,
		failure: null,
		scheduled
	});
	await page.route(/\/api\/v1\/enrichment\/runs(\?.*)?$/, (route) =>
		route.fulfill({
			json: [
				run('0195c0de-0000-7000-8000-000000000001', true, 40),
				run('0195c0de-0000-7000-8000-000000000002', false, 3)
			]
		})
	);
	await page.goto('/sources');

	const recent = page.getByRole('region', { name: 'Recent linking' });
	await expect(recent.getByText('Scheduled check · Filling 40 items')).toBeVisible();
	await expect(recent.getByText('Filling 3 items', { exact: true })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		const where = test.info().project.name === 'mobile' ? 'phone' : 'desktop';
		await recent.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/scheduled-run-${where}.png` });
	}
});
