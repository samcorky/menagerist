import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * From your sources (#1786): what each linked source said when it was last read, under Sources on
 * an item page. The server is answered by the page, so no source is needed.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const daysAgo = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

const state = (provider: string, label: string, over = {}) => ({
	provider,
	label,
	kind: 'movie',
	status: 'read',
	message: null,
	external_id: `${provider}-1`,
	linked: true,
	attribution: `Data from ${label}`,
	read_at: daysAgo(3),
	...over
});

const REVIEW = {
	version: '2026-12-05T12:00:00Z',
	fields: { length: 'Running time', year: 'Release date', name: 'Name' },
	own_fields: [],
	taken_keys: ['length', 'name', 'year'],
	choice_offers: [],
	pictures: [],
	has_cover: false,
	sources: [
		state('tmdb', 'TMDB'),
		state('wikidata', 'Wikidata', { read_at: daysAgo(0.01) }),
		state('open_library', 'Open Library', { status: 'not_yet_read', read_at: null })
	],
	rows: [
		{
			target: 'year',
			current: null,
			outcome: 'agree',
			offers: [
				{ provider: 'tmdb', source_field: 'release_date', value: '1999-03-31' },
				{ provider: 'wikidata', source_field: 'publication date', value: '1999-03-31' }
			],
			proposed: '1999-03-31',
			combined: false,
			chosen_from: ['tmdb'],
			default_pick: 'tmdb',
			status: 'new',
			ticked: true
		},
		{
			target: 'length',
			current: null,
			outcome: 'differ',
			offers: [
				{ provider: 'tmdb', source_field: 'runtime', value: 136 },
				{ provider: 'wikidata', source_field: 'duration', value: 150 }
			],
			proposed: 136,
			combined: false,
			chosen_from: ['tmdb'],
			default_pick: 'tmdb',
			status: 'new',
			ticked: true
		},
		{
			target: 'name',
			current: 'The Matrix',
			outcome: 'agree',
			offers: [{ provider: 'tmdb', source_field: 'title', value: 'The Matrix' }],
			proposed: 'The Matrix',
			combined: false,
			chosen_from: ['tmdb'],
			default_pick: 'tmdb',
			status: 'same',
			ticked: false
		}
	],
	placed: [],
	unmapped: [
		{
			provider: 'tmdb',
			source_field: 'budget',
			value: 63000000,
			target: null,
			options: [],
			new_kinds: ['number', 'text'],
			needs_lookup: false,
			basis: null
		}
	]
};

type Calls = { compared: unknown[]; refreshed: unknown[]; applied: unknown[] };

async function openItem(page: Page, itemId: string, refresh: object = {}): Promise<Calls> {
	const calls: Calls = { compared: [], refreshed: [], applied: [] };
	await page.route('**/enrichment/items/*/comparison', (route) => {
		calls.compared.push(route.request().postDataJSON());
		return route.fulfill({ json: REVIEW });
	});
	await page.route('**/enrichment/items/*/links/refresh', (route) => {
		calls.refreshed.push(route.request().postDataJSON());
		return route.fulfill({ json: { pictures: 0, read: [], failed: [], ...refresh } });
	});
	await page.route('**/enrichment/items/*/comparison/apply', (route) => {
		calls.applied.push(route.request().postDataJSON());
		return route.fulfill({
			json: {
				version: '2026-12-05T12:00:05Z',
				applied: ['year'],
				group_id: 'g1',
				pictures: 0,
				problems: []
			}
		});
	});
	await page.goto(`/items/${itemId}`);
	return calls;
}

const panel = (page: Page) => page.getByTestId('sources-panel');

async function opened(page: Page) {
	await panel(page).getByRole('button', { name: 'From your sources' }).click();
	return panel(page);
}

test('what each source last said shows with when it was read, asking no source', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const calls = await openItem(page, item.id);
	const shown = await opened(page);

	const cards = shown.getByTestId('sources-panel-source');
	await expect(cards).toHaveCount(3);
	await expect(cards.nth(0)).toContainText('Read 3 days ago');
	await expect(cards.nth(0)).toContainText('Data from TMDB');
	await expect(cards.nth(2)).toContainText('Nothing kept from it yet');
	const facts = shown.getByTestId('sources-panel-facts');
	await expect(facts).toContainText('TMDB and Wikidata agree');
	await expect(facts.getByRole('heading', { name: /To add/ })).toBeVisible();
	await expect(facts.getByRole('heading', { name: /Sources disagree/ })).toBeVisible();
	// Facts with no field yet, and what the item already holds, wait behind a count.
	const more = facts.getByRole('button', { name: '1 more from TMDB' });
	const matching = facts.getByRole('button', { name: /^Matches \d+ of your fields$/ });
	await expect(more).toHaveAttribute('aria-expanded', 'false');
	await expect(matching).toHaveAttribute('aria-expanded', 'false');
	await expect(facts.getByText('(no field yet)')).toBeHidden();
	await more.click();
	await matching.click();
	await expect(facts.getByText('(no field yet)')).toBeVisible();
	await expect(facts.getByText('Already on this item').first()).toBeVisible();
	expect(calls.compared).toEqual([{ kept: true }]);
	expect(calls.refreshed.filter((body) => (body as { fresh?: boolean }).fresh)).toEqual([]);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await shown.scrollIntoViewIfNeeded();
		await shown.screenshot({ path: `${shots}/sources-panel-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await shown.scrollIntoViewIfNeeded();
		await shown.screenshot({ path: `${shots}/sources-panel-phone.png` });
	}
});

test('adding a value writes what the panel showed, and can be undone', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const calls = await openItem(page, item.id);
	const shown = await opened(page);

	await shown.getByRole('button', { name: 'Add Release date' }).click();
	await expect(page.getByText('Filled in 1 field')).toBeVisible();
	await shown.getByRole('button', { name: 'Use 150 from Wikidata for Running time' }).click();
	await shown.getByRole('button', { name: '1 more from TMDB' }).click();
	await shown.getByRole('button', { name: 'Add Budget as a field' }).click();

	expect(calls.applied[0]).toEqual({
		version: REVIEW.version,
		fields: [{ target: 'year', provider: 'tmdb' }],
		kept: true
	});
	await expect.poll(() => calls.applied.length).toBe(3);
	expect(calls.applied[1]).toMatchObject({
		fields: [{ target: 'length', provider: 'wikidata' }],
		kept: true
	});
	expect(calls.applied[2]).toMatchObject({
		kept: true,
		mappings: { tmdb: { budget: expect.any(String) } },
		new_fields: [{ label: 'Budget', kind: 'number' }]
	});
});

test('refreshing a source reads it again now, and says when it could not be', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const calls = await openItem(page, item.id, {
		failed: [{ provider: 'tmdb', message: 'TMDB is busy.' }]
	});
	const shown = await opened(page);
	const tmdb = shown.getByTestId('sources-panel-source').nth(0);

	await tmdb.getByRole('button', { name: 'Refresh' }).click();

	await expect(tmdb).toContainText("Couldn't be read just now: TMDB is busy.");
	await expect(tmdb).toContainText('Showing what it gave before.');
	expect(calls.refreshed.at(-1)).toEqual({ providers: ['tmdb'], fresh: true });

	await shown.getByRole('button', { name: 'Refresh all' }).click();
	await expect
		.poll(() => calls.refreshed.at(-1))
		.toEqual({ providers: ['tmdb', 'wikidata', 'open_library'], fresh: true });
});

test('an item type can turn the panel off', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Ticket'));
	const turnedOff = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { settings: { sources_panel: false } }
	});
	expect(turnedOff.ok(), await turnedOff.text()).toBe(true);
	const item = await makeItem(request, 'Glastonbury 2026', type.slug);
	const calls = await openItem(page, item.id);

	// The Files card shows once the item and its type are both read.
	await expect(page.getByText('Files', { exact: true })).toBeVisible();
	await expect(panel(page)).toHaveCount(0);
	expect(calls.compared).toEqual([]);
});

test('one add at a time, and none while the item is being edited', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const calls = await openItem(page, item.id);
	let release = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	await page.route('**/enrichment/items/*/comparison/apply', async (route) => {
		calls.applied.push(route.request().postDataJSON());
		await held;
		return route.fulfill({
			json: {
				version: '2026-12-05T12:00:05Z',
				applied: ['year'],
				group_id: 'g1',
				pictures: 0,
				problems: []
			}
		});
	});
	const shown = await opened(page);

	await shown.getByRole('button', { name: 'Add Release date' }).click();
	const use = shown.getByRole('button', { name: 'Use 150 from Wikidata for Running time' });
	await expect(use).toHaveAttribute('aria-disabled', 'true');
	// Clicked anyway, as a hurried tap would be: it sends nothing.
	await use.click({ force: true });
	release();
	await expect(page.getByText('Filled in 1 field')).toBeVisible();
	expect(calls.applied).toHaveLength(1);

	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(panel(page)).toHaveCount(0);
});
