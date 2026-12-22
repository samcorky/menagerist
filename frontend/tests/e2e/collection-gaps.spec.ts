import { expect, test, type Page } from './fixtures';

/**
 * The gaps a scan found: collections, directors and authors the person has several works of.
 * The findings and the scan are answered by the page.
 */
const finding = (id: string, over: Record<string, unknown>) => ({
	id,
	kind: 'gap',
	provider: 'tmdb',
	hub_kind: 'collection',
	hub_id: '2344',
	hub_title: 'The Matrix Collection',
	group_label: 'Films',
	work_kind: 'movie',
	have: 2,
	total: 4,
	at_least: false,
	missing: [
		{ external_id: '605', title: 'The Matrix Revolutions', details: [], image: null, url: null },
		{
			external_id: '624860',
			title: 'The Matrix Resurrections',
			details: [],
			image: null,
			url: null
		}
	],
	owned_item_ids: [],
	dismissed_at: null,
	item_id: null,
	created_at: '2026-12-22T09:00:00Z',
	updated_at: '2026-12-22T09:00:00Z',
	...over
});

const FILM_ID = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e50';
const OPEN = [
	finding('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e34', {
		kind: 'connection',
		hub_kind: 'movie',
		hub_id: '603',
		hub_title: 'The Matrix',
		group_label: 'Cast',
		work_kind: 'cast',
		have: 2,
		total: 2,
		item_id: FILM_ID,
		missing: [
			{ external_id: '6384', title: 'Keanu Reeves', details: [], image: null, url: null },
			{ external_id: '530', title: 'Carrie-Anne Moss', details: [], image: null, url: null }
		]
	}),
	finding('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31', {}),
	finding('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e32', {
		provider: 'open_library',
		hub_kind: 'author',
		hub_id: 'OL79034A',
		hub_title: 'Frank Herbert',
		group_label: 'Books',
		work_kind: 'work',
		have: 3,
		total: 20,
		at_least: true,
		missing: [
			{ external_id: 'OL1W', title: 'Dune Messiah', details: [], image: null, url: null },
			{ external_id: 'OL2W', title: 'Children of Dune', details: [], image: null, url: null },
			{ external_id: 'OL3W', title: 'God Emperor of Dune', details: [], image: null, url: null }
		]
	})
];
const ASIDE = [
	finding('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e33', {
		hub_title: 'The Dark Knight Collection',
		hub_id: '263',
		have: 2,
		total: 3,
		dismissed_at: '2026-12-22T10:00:00Z'
	})
];

async function answer(page: Page) {
	let open: Record<string, unknown>[] = [...OPEN];
	let aside: Record<string, unknown>[] = [...ASIDE];
	await page.route('**/api/v1/enrichment/runs?*', (route) => route.fulfill({ json: [] }));
	await page.route('**/api/v1/enrichment/findings?*', (route) =>
		route.fulfill({
			json: new URL(route.request().url()).searchParams.has('dismissed') ? aside : open
		})
	);
	await page.route('**/api/v1/enrichment/findings', (route) => route.fulfill({ json: open }));
	await page.route('**/api/v1/enrichment/findings/*/dismiss', (route) => {
		const id = route.request().url().split('/').at(-2);
		const moved = open.find((f) => f.id === id);
		open = open.filter((f) => f.id !== id);
		if (moved) aside = [{ ...moved, dismissed_at: '2026-12-22T11:00:00Z' }, ...aside];
		return route.fulfill({ json: moved });
	});
	await page.route('**/api/v1/enrichment/findings/*/restore', (route) => {
		const id = route.request().url().split('/').at(-2);
		const back = aside.find((f) => f.id === id);
		aside = aside.filter((f) => f.id !== id);
		if (back) open = [...open, { ...back, dismissed_at: null }];
		return route.fulfill({ json: back });
	});
}

async function shot(page: Page, file: string) {
	const dir = process.env.SHOTS_DIR;
	if (dir) await page.screenshot({ path: `${dir}/${file}.png` });
}

test('the page lists the gaps with what is missing, and sets one aside and back', async ({
	page
}) => {
	await answer(page);
	await page.goto('/sources/findings');

	const gaps = page.getByRole('region', { name: 'Gaps in your collection' });
	await expect(gaps.getByText('The Matrix Collection')).toBeVisible();
	await expect(gaps.getByText('You have 2 of 4 films')).toBeVisible();
	await expect(
		gaps.getByText('Missing: The Matrix Revolutions, The Matrix Resurrections')
	).toBeVisible();
	await expect(gaps.getByText('You have 3 of 20 or more books')).toBeVisible();
	await expect(
		gaps.getByText('Missing: Dune Messiah, Children of Dune, God Emperor of Dune and 14 more')
	).toBeVisible();
	await page.waitForLoadState('networkidle');
	await shot(page, 'gaps-desktop');

	await gaps.getByRole('button', { name: 'Set aside The Matrix Collection' }).click();
	await expect(gaps.getByText('You have 2 of 4 films')).toHaveCount(0);
	await gaps.getByRole('button', { name: 'Show set aside (2)' }).click();
	await expect(gaps.getByText('The Dark Knight Collection')).toBeVisible();
	await shot(page, 'gaps-set-aside-desktop');

	await gaps.getByRole('button', { name: 'Bring back The Matrix Collection' }).click();
	await expect(gaps.getByText('You have 2 of 4 films')).toBeVisible();

	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(300);
	await shot(page, 'gaps-phone');
});

test('a gap opens the source page for it', async ({ page }) => {
	await answer(page);
	await page.goto('/sources/findings');

	await page.getByRole('link', { name: /Frank Herbert/ }).click();
	await expect(page).toHaveURL(/\/sources\/open_library\/author\/OL79034A$/);
});

test('scanning starts a run and says so', async ({ page }) => {
	await answer(page);
	let started = false;
	await page.route('**/api/v1/enrichment/findings/scan', (route) => {
		started = true;
		return route.fulfill({
			status: 202,
			json: {
				id: '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40',
				kind: 'scan',
				status: 'queued',
				total: 5,
				done: 0,
				linked: 0,
				to_review: 0,
				to_fill: 0,
				filled: 0,
				found_nothing: 0,
				found: 0,
				failed: 0,
				created_at: '2026-12-22T09:00:00Z',
				started_at: null,
				finished_at: null,
				undone_at: null,
				failure: null,
				results: []
			}
		});
	});
	await page.goto('/sources/findings');

	await page.getByRole('button', { name: 'Scan my collection' }).click();
	await expect(page.getByText('Looking through your collection')).toBeVisible();
	expect(started).toBe(true);
});

test('with no gaps it says to scan', async ({ page }) => {
	await page.route('**/api/v1/enrichment/runs?*', (route) => route.fulfill({ json: [] }));
	await page.route('**/api/v1/enrichment/findings*', (route) => route.fulfill({ json: [] }));
	await page.goto('/sources/findings');

	await expect(page.getByText('No gaps found yet.')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Scan my collection' })).toBeEnabled();
});

test('a film whose cast you own several of offers the connections to make', async ({ page }) => {
	await answer(page);
	await page.goto('/sources/findings');

	const list = page.getByRole('list', { name: 'Connections' });
	await expect(page.getByRole('heading', { name: 'Connections you could make' })).toBeVisible();
	await expect(list.getByText('The Matrix')).toBeVisible();
	await expect(list.getByText('2 people you have in cast not connected')).toBeVisible();
	await expect(list.getByText('Keanu Reeves, Carrie-Anne Moss')).toBeVisible();
	await page.waitForLoadState('networkidle');
	await shot(page, 'connections-desktop');

	await list.getByRole('link', { name: /The Matrix/ }).click();
	await expect(page).toHaveURL(new RegExp(`/items/${FILM_ID}$`));
});
