import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Enriching every item of a type, or those chosen, in one background run (#1792): linked items are
 * filled in at once, the rest left alone and counted. The sources and the run are answered by the
 * page; the run's undo is checked against what it sends.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const RUN_ID = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21';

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

const item = (id: string, over: Record<string, unknown> = {}) => ({
	item_id: id,
	linked: [],
	choose: [],
	failed: [],
	fill: [],
	written: [],
	found: 0,
	differs: [],
	unlinked: false,
	needs_review: false,
	...over
});

function run(over: Record<string, unknown>, results: object[] = []) {
	return {
		id: RUN_ID,
		kind: 'enrich',
		status: 'finished',
		total: 3,
		done: 3,
		linked: 0,
		to_review: 1,
		to_fill: 0,
		filled: 2,
		found_nothing: 0,
		found: 0,
		unlinked: 1,
		failed: 0,
		created_at: '2026-12-27T19:00:00Z',
		started_at: null,
		finished_at: null,
		undone_at: null as string | null,
		failure: null,
		scheduled: false,
		results,
		...over
	};
}

async function shot(page: Page, name: string) {
	if (!process.env.SHOTS_DIR) return;
	const where = process.env.SHOTS_PHONE ? 'phone' : 'desktop';
	await page.screenshot({ path: `${process.env.SHOTS_DIR}/${name}-${where}.png` });
}

async function sourcesOn(page: Page) {
	if (process.env.SHOTS_PHONE) await page.setViewportSize({ width: 360, height: 740 });
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
}

test('every item of a type can be enriched in a run, after saying what it does', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const one = await makeItem(request, 'Val Kilmer', type.slug);
	const two = await makeItem(request, 'Frank Herbert', type.slug);
	await sourcesOn(page);
	const sent: { kind: string; item_ids: string[] }[] = [];
	await page.route('**/api/v1/enrichment/runs', (route) => {
		sent.push(route.request().postDataJSON());
		return route.fulfill({ status: 202, json: run({ status: 'queued', done: 0, filled: 0 }) });
	});
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({}) })
	);
	await page.goto(`/items?type=${type.slug}`);

	await page.getByRole('button', { name: `Enrich all ${type.label} items` }).click();
	const dialog = page.getByRole('dialog', { name: 'Enrich 2 items' });
	await expect(dialog.getByText(/It links nothing/)).toBeVisible();
	await shot(page, 'enrich-all-dialog');
	expect(sent).toEqual([]);
	await dialog.getByRole('button', { name: 'Start enriching' }).click();

	await expect(page).toHaveURL(new RegExp(`/sources/runs/${RUN_ID}$`));
	expect(sent[0].kind).toBe('enrich');
	expect([...sent[0].item_ids].sort()).toEqual([one.id, two.id].sort());
});

test('chosen items can be enriched from the selection bar', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Person'));
	await makeItem(request, 'Val Kilmer', type.slug);
	await sourcesOn(page);
	const sent: { kind: string }[] = [];
	await page.route('**/api/v1/enrichment/runs', (route) => {
		sent.push(route.request().postDataJSON());
		return route.fulfill({ status: 202, json: run({ status: 'queued', done: 0 }) });
	});
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: run({}) })
	);
	await page.goto(`/items?type=${type.slug}`);

	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('checkbox', { name: 'Select all' }).click();
	await page.getByRole('button', { name: 'Enrich', exact: true }).click();
	await page
		.getByRole('dialog', { name: 'Enrich 1 item' })
		.getByRole('button', {
			name: 'Start enriching'
		})
		.click();

	await expect(page).toHaveURL(new RegExp(`/sources/runs/${RUN_ID}$`));
	expect(sent.map((one) => one.kind)).toEqual(['enrich']);
});

test('the run says what it filled and left, and its undo puts the values back', async ({
	page,
	request
}) => {
	const differs = await makeItem(request, 'Val Kilmer');
	await sourcesOn(page);
	let current = run({}, [
		item(differs.id, { written: ['born'], differs: ['name', 'died'], needs_review: true }),
		item('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31', { written: ['born'] }),
		item('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e32', { unlinked: true })
	]);
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}`, (route) =>
		route.fulfill({ json: current })
	);
	const undone: string[] = [];
	await page.route(`**/api/v1/nodes/runs/${RUN_ID}/undo`, (route) => {
		undone.push('values');
		return route.fulfill({
			json: {
				run_id: RUN_ID,
				undo_run_id: '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40',
				items: [differs.id, '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e31'].map((id, at) => ({
					entry_id: `01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e5${at}`,
					item_id: id,
					restored: ['born'],
					skipped: [],
					reversed: false
				}))
			}
		});
	});
	await page.route(`**/api/v1/enrichment/runs/${RUN_ID}/undo`, (route) => {
		undone.push('run');
		current = { ...current, undone_at: '2026-12-27T20:00:00Z' };
		return route.fulfill({ json: { removed: 0 } });
	});
	await page.goto(`/sources/runs/${RUN_ID}`);

	await expect(page.getByRole('heading', { name: 'Enriching 3 items' })).toBeVisible();
	await expect(page.getByText('2 enriched · 1 needs you · 1 not linked yet')).toBeVisible();
	const needsYou = page.getByRole('region', { name: 'Needs you' });
	await expect(
		needsYou.getByText('Your sources hold other values for 2 fields: review them on the item')
	).toBeVisible();
	await shot(page, 'enrich-run');

	await page.getByRole('button', { name: 'Undo' }).click();
	await page.getByRole('button', { name: 'Put back what it filled in' }).click();
	await expect(page.getByText('Put back 2 items')).toBeVisible();
	expect(undone).toEqual(['values', 'run']);
	await expect(page.getByRole('status').filter({ hasText: 'Undone' })).toBeVisible();
});
