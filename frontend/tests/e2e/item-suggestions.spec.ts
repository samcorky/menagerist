import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * An item linked at one source is offered its records at the type's others (#1103). The sources
 * are answered by the page, so the test needs no outside service.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const LINK = { external_id: '5576', kind: 'person', fetched_at: '2026-12-01T12:00:00Z' };

const source = (provider: string, label: string, linked = false) => ({
	provider,
	provider_label: label,
	kind: 'person',
	kind_label: 'People',
	link: linked ? { ...LINK, applied_at: null } : null,
	attribution: null,
	gave: [],
	search_hint: null
});

const suggestion = (
	provider: string,
	label: string,
	id: string | null,
	failure: string | null = null
) => ({
	provider,
	provider_label: label,
	kind: 'person',
	kind_label: 'People',
	type_ids: [],
	failure,
	has_more: false,
	records: id
		? [
				{
					external_id: id,
					title: 'Val Kilmer',
					details: ['American actor'],
					image_url: null,
					url: null,
					item_ids: [],
					edition_item_ids: []
				}
			]
		: []
});

async function open(
	page: Page,
	request: Parameters<typeof makeItemType>[0],
	linked: boolean,
	answer: () => object[]
) {
	const type = await makeItemType(request, uniqueName('Person'));
	const item = await makeItem(request, 'Val Kilmer', type.slug);
	const calls = { asked: 0, links: [] as string[] };
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				source('tmdb', 'TMDB', linked),
				source('wikidata', 'Wikidata'),
				source('open_library', 'Open Library')
			]
		})
	);
	await page.route('**/enrichment/items/*/suggestions', (route) => {
		calls.asked += 1;
		return route.fulfill({ json: answer() });
	});
	await page.route('**/enrichment/items/*/links/*', (route) => {
		const provider = route.request().url().split('/').pop() ?? '';
		const { external_id } = route.request().postDataJSON() as { external_id: string };
		calls.links.push(`${provider}:${external_id}`);
		return route.fulfill({ json: { ...LINK, external_id, applied_at: null } });
	});
	await page.goto(`/items/${item.id}`);
	return { card: page.getByTestId('item-sources'), calls };
}

const both = () => [
	suggestion('wikidata', 'Wikidata', 'Q191084'),
	suggestion('open_library', 'Open Library', 'OL1A')
];

test('suggestions are asked for with a button, then linked together', async ({ page, request }) => {
	const { card, calls } = await open(page, request, true, both);
	const find = card.getByRole('button', { name: 'Find at your other sources' });
	await expect(find).toBeVisible();
	expect(calls.asked).toBe(0);

	await find.click();
	await expect(card.getByText('Also found at Wikidata: Val Kilmer')).toBeVisible();
	await expect(card.getByText('Also found at Open Library: Val Kilmer')).toBeVisible();
	expect(calls.links).toEqual([]);

	await card.getByRole('button', { name: 'Link all' }).click();

	await expect(card.getByRole('button', { name: /^Unlink from/ })).toHaveCount(3);
	expect(calls.links).toEqual(['wikidata:Q191084', 'open_library:OL1A']);
	await expect(card.getByText(/Also found at/)).toHaveCount(0);
	await expect(find).toHaveCount(0);
});

test('one suggestion is linked by itself', async ({ page, request }) => {
	const { card, calls } = await open(page, request, true, () => [
		suggestion('wikidata', 'Wikidata', 'Q191084'),
		suggestion('open_library', 'Open Library', null, 'Open Library could not be reached.')
	]);
	await card.getByRole('button', { name: 'Find at your other sources' }).click();
	await expect(card.getByText('Open Library could not be reached.')).toBeVisible();
	await expect(card.getByRole('button', { name: 'Link all' })).toHaveCount(0);

	await card.getByRole('button', { name: 'Link Val Kilmer at Wikidata' }).click();

	await expect(card.getByRole('button', { name: 'Unlink from Wikidata' })).toBeVisible();
	expect(calls.links).toEqual(['wikidata:Q191084']);
});

test('when no source knows the record it says so', async ({ page, request }) => {
	const { card } = await open(page, request, true, () => []);

	await card.getByRole('button', { name: 'Find at your other sources' }).click();

	await expect(card.getByText("Your other sources don't know this one.")).toBeVisible();
});

test('an item linked nowhere has nothing to go on', async ({ page, request }) => {
	const { card, calls } = await open(page, request, false, both);

	await expect(card.getByText('Not linked to a record yet')).toHaveCount(3);
	await expect(card.getByRole('button', { name: 'Find at your other sources' })).toHaveCount(0);
	expect(calls.asked).toBe(0);
});

test('linking through the search then looks for the rest', async ({ page, request }) => {
	await page.route('**/enrichment/items/*/search', (route) =>
		route.fulfill({
			json: [
				{
					external_id: '5576',
					title: 'Val Kilmer',
					details: [],
					image_url: null,
					url: null
				}
			]
		})
	);
	const { card, calls } = await open(page, request, false, () => [
		suggestion('wikidata', 'Wikidata', 'Q191084')
	]);

	await card.getByRole('button', { name: 'Link to a record at TMDB' }).click();
	await page.getByRole('button', { name: 'Link Val Kilmer', exact: true }).click();

	await expect(card.getByText('Also found at Wikidata: Val Kilmer')).toBeVisible();
	expect(calls.asked).toBe(1);
});
