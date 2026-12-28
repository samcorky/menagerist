import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Linking several items in one background run (#1108). The sources and the run are answered by
 * the page, so the test needs no outside service or worker.
 */
const { makeItemType, makeItem, makeCollection, addToCollection, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const RUN_ID = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20';

const providers = [
	{
		key: 'wikidata',
		label: 'Wikidata',
		needs_api_key: false,
		kinds: [{ key: 'person', label: 'People' }],
		attribution: null,
		website: null
	}
];

function run(over: Record<string, unknown>, results: object[] = []) {
	return {
		id: RUN_ID,
		kind: 'link',
		status: 'finished',
		total: 2,
		done: 2,
		linked: 1,
		to_review: results.length,
		to_fill: 0,
		filled: 0,
		found_nothing: 0,
		found: 0,
		unlinked: 0,
		failed: 0,
		created_at: '2026-12-04T19:00:00Z',
		started_at: null,
		finished_at: null,
		undone_at: null,
		failure: null,
		results,
		...over
	};
}

const needsPick = (item: string) => ({
	item_id: item,
	linked: [],
	choose: ['wikidata'],
	failed: [],
	fill: [],
	written: [],
	differs: [],

	unlinked: false,

	needs_review: true
});

async function sourcesOn(page: Page) {
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
}

test('selected items can be linked in a run, after saying what it does', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const first = await makeItem(request, 'Val Kilmer', type.slug);
	await makeItem(request, 'Frank Herbert', type.slug);
	await sourcesOn(page);
	let sent: { kind: string; item_ids: string[] } | null = null;
	await page.route('**/api/v1/enrichment/runs', (route) => {
		sent = route.request().postDataJSON();
		return route.fulfill({ status: 202, json: run({ status: 'queued', done: 0, linked: 0 }) });
	});
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({}) })
	);
	await page.goto(`/items?type=${type.slug}`);

	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('checkbox', { name: 'Select all' }).click();
	await page.getByRole('button', { name: 'Link to sources' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByText(/changes no values/)).toBeVisible();
	expect(sent).toBeNull();
	await dialog.getByRole('button', { name: 'Start linking' }).click();

	await expect(page).toHaveURL(new RegExp(`/sources/runs/${RUN_ID}$`));
	await expect(page.getByRole('heading', { name: 'Linking 2 items' })).toBeVisible();
	expect(sent!.kind).toBe('link');
	expect(sent!.item_ids).toContain(first.id);
});

test('a run is watched, paused and resumed', async ({ page }) => {
	await sourcesOn(page);
	let status = 'running';
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({ status, done: 1 }) })
	);
	for (const [step, next] of [
		['pause', 'paused'],
		['resume', 'running']
	]) {
		await page.route(`**/api/v1/enrichment/runs/${RUN_ID}/${step}`, (route) => {
			status = next;
			return route.fulfill({ json: run({ status, done: 1 }) });
		});
	}
	await page.goto(`/sources/runs/${RUN_ID}`);
	await expect(page.getByText('Working: 1 of 2')).toBeVisible();

	await page.getByRole('button', { name: 'Pause' }).click();
	await expect(page.getByText('Paused at 1 of 2')).toBeVisible();
	await page.getByRole('button', { name: 'Resume' }).click();

	await expect(page.getByText('Working: 1 of 2')).toBeVisible();
	// It looks again by itself while the run is moving.
	status = 'finished';
	await expect(page.getByText('Finished')).toBeVisible();
});

test('what needs you is listed, dismissed, and the run undone after asking', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Val'));
	await sourcesOn(page);
	let results: object[] = [needsPick(item.id)];
	let undone: string | null = null;
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({ undone_at: undone }, results) })
	);
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}/items/${item.id}/dismiss`, (route) => {
		results = [];
		return route.fulfill({ json: run({}, results) });
	});
	let undos = 0;
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}/undo`, (route) => {
		undos += 1;
		undone = '2026-12-04T20:00:00Z';
		return route.fulfill({ json: { removed: 1 } });
	});
	await page.goto(`/sources/runs/${RUN_ID}`);

	const needs = page.getByRole('region', { name: 'Needs you' });
	await expect(needs.getByRole('link', { name: item.name })).toHaveAttribute(
		'href',
		`/items/${item.id}`
	);
	await expect(needs.getByText('Several records at Wikidata: pick one')).toBeVisible();
	await needs.getByRole('button', { name: `Dismiss ${item.name}` }).click();
	await expect(page.getByText('Nothing is waiting for you.')).toBeVisible();

	await page.getByRole('button', { name: 'Undo', exact: true }).click();
	expect(undos).toBe(0);
	await page.getByRole('button', { name: 'Remove the links it made' }).click();

	await expect(page.getByText('Undone', { exact: true })).toBeVisible();
	expect(undos).toBe(1);
});

const linkedItem = (item: string, linked: object[]) => ({
	item_id: item,
	linked,
	choose: [],
	failed: [],
	fill: [],
	written: [],
	differs: [],

	unlinked: false,

	needs_review: false
});

test('what a run linked is listed with the time, as a table and as cards, and kept after an undo', async ({
	page,
	request
}) => {
	const dune = await makeItem(request, uniqueName('Dune'));
	const emma = await makeItem(request, uniqueName('Emma'));
	await sourcesOn(page);
	let undone: string | null = null;
	const results = [
		linkedItem(dune.id, [
			{
				provider: 'wikidata',
				external_id: 'Q190192',
				title: 'Dune (novel)',
				made_at: '2026-12-04T19:00:03Z',
				// Linked because its sources agreed on who it is (#1782).
				because: 'Open Library and Wikidata agree: ISBN 9780441013593'
			}
		]),
		// A run from before links were timed has no time to show.
		linkedItem(emma.id, [{ provider: 'wikidata', external_id: 'Q1', title: 'Emma', made_at: null }])
	];
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({
			json: run(
				{
					undone_at: undone,
					linked: 2,
					started_at: '2026-12-04T19:00:00Z',
					finished_at: '2026-12-04T19:03:30Z'
				},
				results
			)
		})
	);
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}/undo`, (route) => {
		undone = '2026-12-04T20:00:00Z';
		return route.fulfill({ json: { removed: 2 } });
	});
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto(`/sources/runs/${RUN_ID}`);

	// When it was worked is a range, and each link has its own exact time.
	await expect(page.getByTestId('run-time')).toContainText(' – ');
	const linked = page.getByTestId('run-linked');
	await expect(linked).toContainText('Linked (2)');
	const table = linked.getByRole('table', { name: 'Links made' });
	await expect(table.getByRole('columnheader')).toHaveText([
		'Item',
		'Source',
		'Matched to',
		'When'
	]);
	const row = table.getByRole('row').filter({ hasText: dune.name });
	await expect(row.getByRole('link', { name: dune.name })).toHaveAttribute(
		'href',
		`/items/${dune.id}`
	);
	await expect(row).toContainText('Wikidata');
	await expect(row).toContainText('Dune (novel)');
	await expect(row).toContainText('Q190192');
	await expect(row.locator('time')).toHaveAttribute('datetime', '2026-12-04T19:00:03Z');
	await expect(row.locator('time')).toContainText(/\d:\d\d:03/);
	await expect(row).toContainText(
		'Linked because Open Library and Wikidata agree: ISBN 9780441013593'
	);
	if (process.env.SHOTS_DIR)
		await linked.screenshot({ path: `${process.env.SHOTS_DIR}/agreed-desktop.png` });
	await expect(table.getByRole('row').filter({ hasText: emma.name }).locator('time')).toHaveCount(
		0
	);

	// On a phone the same links are cards.
	await page.setViewportSize({ width: 390, height: 800 });
	const cards = linked.getByRole('list', { name: 'Links made' });
	await expect(cards.getByRole('listitem')).toHaveCount(2);
	await expect(cards.getByRole('listitem').first()).toContainText('Wikidata: Dune (novel)');
	await expect(cards.getByRole('listitem').first()).toContainText('Linked because');
	await expect(cards.getByRole('listitem').first()).toContainText(dune.name);
	if (process.env.SHOTS_DIR)
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/agreed-phone.png` });
	await expect(linked.getByText('Removed')).toHaveCount(0);

	// An undone run still says what it linked, marked as removed.
	await page.getByRole('button', { name: 'Undo', exact: true }).click();
	await page.getByRole('button', { name: 'Remove the links it made' }).click();
	await expect(page.getByText('Undone', { exact: true })).toBeVisible();
	await expect(linked.getByText('Removed')).toBeVisible();
	await expect(cards.getByRole('listitem')).toHaveCount(2);
});

test('a run that linked nothing has no Linked list', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Val'));
	await sourcesOn(page);
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({ linked: 0 }, [needsPick(item.id)]) })
	);
	await page.goto(`/sources/runs/${RUN_ID}`);

	await expect(page.getByRole('region', { name: 'Needs you' })).toBeVisible();
	await expect(page.getByTestId('run-linked')).toHaveCount(0);
});

test('recent runs are listed on the Sources page', async ({ page }) => {
	await sourcesOn(page);
	await page.route('**/api/v1/enrichment/runs?*', (route) => route.fulfill({ json: [run({})] }));
	await page.goto('/sources');

	const recent = page.getByRole('region', { name: 'Recent linking' });
	await expect(recent.getByRole('link', { name: /Linking 2 items/ })).toHaveAttribute(
		'href',
		`/sources/runs/${RUN_ID}`
	);
});

const makesRun = async (page: Page) => {
	const sent: { item_ids: string[] }[] = [];
	await page.route('**/api/v1/enrichment/runs', (route) => {
		sent.push(route.request().postDataJSON());
		return route.fulfill({ status: 202, json: run({ status: 'queued', done: 0, linked: 0 }) });
	});
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({}) })
	);
	return sent;
};

test('every item of a type can be linked without selecting them', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const one = await makeItem(request, 'Val Kilmer', type.slug);
	const two = await makeItem(request, 'Frank Herbert', type.slug);
	await sourcesOn(page);
	const sent = await makesRun(page);
	await page.goto(`/items?type=${type.slug}`);

	await page.getByRole('button', { name: `Link all ${type.label} items` }).click();
	const dialog = page.getByRole('dialog', { name: 'Link 2 items to sources' });
	expect(sent).toEqual([]);
	await dialog.getByRole('button', { name: 'Start linking' }).click();

	await expect(page).toHaveURL(new RegExp(`/sources/runs/${RUN_ID}$`));
	expect([...sent[0].item_ids].sort()).toEqual([one.id, two.id].sort());
});

test('a whole collection can be linked, and an empty one says so', async ({ page, request }) => {
	const full = await makeCollection(request, uniqueName('Signers'));
	const empty = await makeCollection(request, uniqueName('Nothing'));
	const item = await makeItem(request, 'Val Kilmer');
	await addToCollection(request, full.id, [item.id]);
	await sourcesOn(page);
	const sent = await makesRun(page);

	await page.goto(`/collections/${empty.id}`);
	await page.getByRole('button', { name: 'Link whole collection to sources' }).click();
	await expect(page.getByText('There are no items here to link.')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Start linking' })).toBeDisabled();

	await page.goto(`/collections/${full.id}`);
	await page.getByRole('button', { name: 'Link whole collection to sources' }).click();
	await page
		.getByRole('dialog', { name: 'Link 1 item to sources' })
		.getByRole('button', { name: 'Start linking' })
		.click();

	await expect(page).toHaveURL(new RegExp(`/sources/runs/${RUN_ID}$`));
	expect(sent).toEqual([{ kind: 'link', item_ids: [item.id] }]);
});

async function shot(page: Page, file: string) {
	const dir = process.env.SHOTS_DIR;
	if (dir) await page.screenshot({ path: `${dir}/${file}.png` });
}

test('a fill run lists the details it found and writes them only when asked', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const first = await makeItem(request, 'Val Kilmer', type.slug);
	const second = await makeItem(request, 'Frank Herbert', type.slug);
	await sourcesOn(page);
	let sent: { kind: string; item_ids: string[] } | null = null;
	let written = false;
	const found = (item: string) => ({
		item_id: item,
		linked: [],
		choose: [],
		failed: [],
		fill: written
			? []
			: [
					{ key: 'year', title: 'Year', value: '1999' },
					{ key: 'tags', title: 'Tags', value: ['drama', 'cult'] }
				],
		written: written ? ['year', 'tags'] : [],
		differs: [],

		unlinked: false,

		needs_review: false
	});
	const body = () =>
		run(
			{
				kind: 'fill',
				linked: 2,
				to_review: 0,
				to_fill: written ? 0 : 2,
				filled: written ? 2 : 0
			},
			[found(first.id), found(second.id)]
		);
	await page.route('**/api/v1/enrichment/runs', (route) => {
		sent = route.request().postDataJSON();
		return route.fulfill({ status: 202, json: run({ kind: 'fill', status: 'queued', done: 0 }) });
	});
	let applied: { item_ids: string[] | null } | null = null;
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}/apply`, (route) => {
		applied = route.request().postDataJSON();
		written = true;
		return route.fulfill({ json: { run: body(), filled: 2, failed: [] } });
	});
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: body() })
	);
	await page.goto(`/items?type=${type.slug}`);

	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('checkbox', { name: 'Select all' }).click();
	await page.getByRole('button', { name: 'Link to sources' }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByLabel('Also find details to fill in').check();
	await shot(page, 'fill-dialog');
	await dialog.getByRole('button', { name: 'Start linking and filling' }).click();

	expect(sent!.kind).toBe('fill');
	await expect(page.getByRole('heading', { name: 'Filling 2 items' })).toBeVisible();
	const ready = page.getByRole('region', { name: 'Ready to fill in' });
	await expect(ready.getByText('Year: 1999 · Tags: drama, cult')).toHaveCount(2);
	await expect(dialog).toHaveCount(0);
	await expect(page.getByRole('heading', { name: 'My items' })).toHaveCount(0);
	await page.waitForLoadState('networkidle');
	await page.waitForTimeout(500);
	await shot(page, 'fill-run-desktop');
	await page.setViewportSize({ width: 390, height: 844 });
	await shot(page, 'fill-run-phone');
	await page.setViewportSize({ width: 1280, height: 720 });
	expect(applied).toBeNull();

	await ready.getByRole('button', { name: 'Fill in 2 items' }).click();

	await expect(page.getByText('2 filled in')).toBeVisible();
	await expect(ready).toHaveCount(0);
	expect(applied!.item_ids).toBeNull();
});
