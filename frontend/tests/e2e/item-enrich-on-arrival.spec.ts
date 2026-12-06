import { expect, test } from './fixtures';
import { ownedData, uniqueName, waitForLayersClosed } from './helpers';

/**
 * An item made from a record at a source arrives with `?enrich=<source>`: its review opens at once
 * so the person can choose which fields to fill, and the address is cleaned so a reload does not
 * open it again. The server is answered by the page, so no source is needed.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const LINK = {
	external_id: '603',
	kind: 'movie',
	fetched_at: '2026-12-01T12:00:00Z',
	applied_at: null as string | null
};

async function itemWith(
	page: import('./fixtures').Page,
	link: typeof LINK | null,
	rows: unknown[] = [],
	fields: Record<string, string> = {}
) {
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					link,
					attribution: null,
					website: null,
					gave: [],
					search_hint: null
				}
			]
		})
	);
	await page.route('**/enrichment/items/*/review', (route) =>
		route.fulfill({
			json: {
				rows,
				external_id: '603',
				kind: 'movie',
				linked: true,
				attribution: null,
				can_apply: true,
				version: 'v1',
				fields,
				own_fields: [],
				taken_keys: [],
				choice_offers: []
			}
		})
	);
}

test('an item arriving with ?enrich opens its review and cleans the address', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await itemWith(page, LINK);

	await page.goto(`/items/${item.id}?enrich=tmdb`);

	await expect(page.getByRole('dialog', { name: 'Fill in from TMDB' })).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}$`));
});

test('reloading after that does not open the review again', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await itemWith(page, LINK);
	await page.goto(`/items/${item.id}?enrich=tmdb`);
	await expect(page.getByRole('dialog', { name: 'Fill in from TMDB' })).toBeVisible();
	await page.keyboard.press('Escape');
	// The closed review steps back through history a moment later; a reload before that lands
	// is aborted by it.
	await waitForLayersClosed(page);

	await page.reload();

	await expect(page.getByTestId('item-sources')).toBeVisible();
	await expect(page.getByRole('dialog', { name: 'Fill in from TMDB' })).toHaveCount(0);
});

test('a source the item has no link to opens nothing', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await itemWith(page, null);

	await page.goto(`/items/${item.id}?enrich=tmdb`);

	await expect(page.getByTestId('item-sources')).toBeVisible();
	await expect(page.getByRole('dialog')).toHaveCount(0);
});

test("an item's sources say when values were applied, or only fetched", async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await itemWith(page, LINK);
	await page.goto(`/items/${item.id}`);
	const sources = page.getByTestId('item-sources');
	await expect(sources).toContainText(
		/Linked to a record at TMDB, fetched (1 December|December 1,) 2026/
	);

	await page.unroute('**/enrichment/items/*/sources');
	await itemWith(page, { ...LINK, applied_at: '2026-12-03T12:00:00Z' });
	await page.reload();
	await expect(sources).toContainText(/Applied from TMDB on (3 December|December 3,) 2026/);
});

test('a matched source on an item links to its record', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await itemWith(page, LINK);

	await page.goto(`/items/${item.id}`);

	await expect(page.getByRole('link', { name: 'View the record at TMDB' })).toHaveAttribute(
		'href',
		'/sources/tmdb/movie/603'
	);
});

test('a row says why it goes where it does when that is not the same name', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const row = (source_field: string, target: string, basis: string, value: string) => ({
		source_field,
		value,
		target,
		converted: value,
		current: null,
		status: 'new',
		ticked: true,
		options: [target],
		new_kinds: [],
		basis
	});
	await itemWith(
		page,
		LINK,
		[
			row('title', 'name', 'same_name', 'The Matrix'),
			row('author', 'written_by', 'similar_name', 'The Wachowskis'),
			row('runtime', 'minutes', 'chosen', '136')
		],
		{ name: 'Name', written_by: 'Authors', minutes: 'Minutes' }
	);

	await page.goto(`/items/${item.id}?enrich=tmdb`);

	const why = page.getByRole('dialog', { name: 'Fill in from TMDB' }).getByTestId('review-row-why');
	await expect(why).toHaveText(['Similar name: Authors', 'Your saved choice']);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/why-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${shots}/why-phone.png` });
	}
});
