import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Enriching an item in one click (#1046). The server is answered by the page, so no source is
 * needed; the real use case is covered by the backend tests.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const link = {
	external_id: 'tmdb-1',
	kind: 'movie',
	fetched_at: '2026-12-05T12:00:00Z',
	applied_at: null
};
const sources = (linked: boolean) => [
	{
		provider: 'tmdb',
		provider_label: 'TMDB',
		kind: 'movie',
		kind_label: 'Films',
		link: linked ? link : null,
		attribution: null,
		website: null,
		gave: [],
		search_hint: null
	}
];

const FILLED = {
	outcome: 'filled',
	linked: [],
	applied: ['year', 'length', 'tagline', 'rating', 'studio', 'country'],
	skipped: ['name'],
	filled_by: { tmdb: 6 },
	review: {},
	group_id: '00000000-0000-7000-8000-0000000000a1'
};

async function shot(page: Page, name: string) {
	if (!process.env.SHOTS_DIR) return;
	// Let the toast finish sliding in, so the picture shows it whole.
	await page.waitForTimeout(800);
	await page.screenshot({ path: `${process.env.SHOTS_DIR}/${name}.png` });
}

async function open(
	page: Page,
	itemId: string,
	answer: unknown,
	linked = true,
	shown: unknown[] = sources(linked)
) {
	const asked: string[] = [];
	await page.route('**/enrichment/items/*/sources', (route) => route.fulfill({ json: shown }));
	await page.route('**/enrichment/items/*/enrich', (route) => {
		asked.push(route.request().method());
		return route.fulfill({ json: answer });
	});
	await page.goto(`/items/${itemId}`);
	return asked;
}

test('one click fills the item and says what it did', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const asked = await open(page, item.id, FILLED);

	await page.getByRole('button', { name: 'Enrich', exact: true }).click();

	const toast = page.locator('[data-sonner-toast]').first();
	await expect(toast).toContainText('Filled 6 fields from TMDB');
	await expect(toast).toContainText('1 field differs and was left alone.');
	await expect(toast.getByRole('button', { name: 'Undo' })).toBeVisible();
	await expect(toast.getByRole('button', { name: 'Review' })).toBeVisible();
	expect(asked).toEqual(['POST']);
	await shot(page, 'enrich-now-filled');
});

test('the filled toast offers to undo it', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await open(page, item.id, FILLED);
	const undone: string[] = [];
	await page.route('**/nodes/runs/*/undo', (route) => {
		undone.push(route.request().url().split('/').slice(-2)[0]);
		return route.fulfill({
			json: {
				run_id: '00000000-0000-7000-8000-0000000000a1',
				undo_run_id: '00000000-0000-7000-8000-0000000000a2',
				items: [{ item_id: 'i', restored: ['year'], reversed: false, skipped: [] }]
			}
		});
	});

	await page.getByRole('button', { name: 'Enrich', exact: true }).click();
	await page.locator('[data-sonner-toast]').first().getByRole('button', { name: 'Undo' }).click();

	await expect(page.getByText('Put back as it was')).toBeVisible();
	expect(undone).toEqual(['00000000-0000-7000-8000-0000000000a1']);
});

test('nothing certain says why and offers the review', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await open(
		page,
		item.id,
		{
			outcome: 'needs_review',
			linked: [],
			applied: [],
			skipped: [],
			filled_by: {},
			review: { tmdb: 'No match at TMDB yet.' },
			group_id: null
		},
		false
	);

	await page.getByRole('button', { name: 'Enrich', exact: true }).click();

	const toast = page.locator('[data-sonner-toast]').first();
	await expect(toast).toContainText("Couldn't be sure of a match");
	await expect(toast).toContainText('No match at TMDB yet.');
	await shot(page, 'enrich-now-review');
	await toast.getByRole('button', { name: 'Review' }).click();
	await expect(page.getByRole('dialog')).toBeVisible();
});

test('a failure is reported and the item left alone', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({ json: sources(true) })
	);
	await page.route('**/enrichment/items/*/enrich', (route) =>
		route.fulfill({ status: 500, json: { title: 'Server error', detail: 'It broke.' } })
	);
	await page.goto(`/items/${item.id}`);

	await page.getByRole('button', { name: 'Enrich', exact: true }).click();

	await expect(page.locator('[data-sonner-toast]').first()).toBeVisible();
	await expect(page.getByText('Filled')).toHaveCount(0);
});

test('on a phone the button and the toast fit the screen', async ({ page, request }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await open(page, item.id, FILLED);

	const button = page.getByRole('button', { name: 'Enrich', exact: true });
	await button.scrollIntoViewIfNeeded();
	await button.click();

	const toast = page.locator('[data-sonner-toast]').first();
	await expect(toast).toContainText('Filled 6 fields from TMDB');
	const box = (await toast.boundingBox())!;
	expect(box.x).toBeGreaterThanOrEqual(0);
	expect(box.x + box.width).toBeLessThanOrEqual(390);
	await shot(page, 'enrich-now-phone');
});

const several = [
	{ ...sources(true)[0], provider: 'wikidata', provider_label: 'Wikidata' },
	sources(true)[0],
	{ ...sources(false)[0], provider: 'open_library', provider_label: 'Open Library' }
];

test('with several sources one button fills from those that are certain', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const asked = await open(
		page,
		item.id,
		{
			...FILLED,
			applied: ['year', 'length', 'tagline', 'rating', 'studio'],
			skipped: [],
			filled_by: { wikidata: 2, tmdb: 3 },
			review: { open_library: 'No match at Open Library yet.' }
		},
		true,
		several
	);

	await expect(page.getByRole('button', { name: 'Enrich', exact: true })).toHaveCount(1);
	await expect(page.getByRole('button', { name: 'Fill in from all sources' })).toBeVisible();
	await page.getByRole('button', { name: 'Enrich', exact: true }).click();

	await expect(page.locator('[data-sonner-toast]').first()).toContainText(
		'Filled 5 fields from TMDB and Wikidata'
	);
	expect(asked).toEqual(['POST']);
	await shot(page, 'enrich-now-several');
});

const rowOf = (status: string, ticked: boolean) => ({
	target: 'year',
	current: null,
	outcome: 'only',
	offers: [],
	proposed: '1999',
	chosen_from: ['tmdb'],
	default_pick: 'tmdb',
	status,
	ticked
});

async function compared(page: Page, itemId: string, rows: unknown[]) {
	await page.route('**/enrichment/items/*/comparison', (route) =>
		route.fulfill({
			json: {
				rows,
				placed: [],
				unmapped: [],
				sources: [],
				version: 'v1',
				fields: {},
				own_fields: [],
				taken_keys: [],
				choice_offers: {}
			}
		})
	);
	await open(page, itemId, FILLED);
}

test('the card says how many fields the sources could fill in', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await compared(page, item.id, [
		rowOf('new', true),
		rowOf('source_changed', true),
		rowOf('same', false)
	]);

	const line = page.getByTestId('sources-update-line');
	await expect(line).toHaveText('Your sources have something to add to 2 fields.');
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/update-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await line.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/update-phone.png` });
	}
});

test('the card says nothing when the sources have nothing to add', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await compared(page, item.id, [rowOf('same', false)]);

	await expect(page.getByRole('button', { name: 'Enrich', exact: true })).toBeVisible();
	await expect(page.getByTestId('sources-update-line')).toHaveCount(0);
});
