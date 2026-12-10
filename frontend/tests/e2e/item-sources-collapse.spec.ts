import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The Sources card on an item's page folds away, remembers that, sits below Connected to, and
 * opens itself for a review asked for in the address (#1282). The sources are answered by the
 * page, so the test needs no outside service.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const source = (provider: string, label: string, linked: boolean) => ({
	provider,
	provider_label: label,
	kind: 'person',
	kind_label: 'People',
	link: linked
		? {
				external_id: '5576',
				kind: 'person',
				fetched_at: '2026-12-01T12:00:00Z',
				applied_at: null
			}
		: null,
	attribution: null,
	gave: [],
	search_hint: null
});

async function open(page: Page, request: Parameters<typeof makeItemType>[0], linked: boolean) {
	const type = await makeItemType(request, uniqueName('Person'));
	const item = await makeItem(request, 'Val Kilmer', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [source('tmdb', 'TMDB', linked), source('wikidata', 'Wikidata', false)]
		})
	);
	await page.goto(`/items/${item.id}`);
	return item;
}

const card = (page: Page) => page.getByTestId('item-sources');
const toggle = (page: Page) => page.getByTestId('item-sources-toggle');

test('folds away with a summary, and remembers it on the next visit', async ({ page, request }) => {
	test.setTimeout(120_000);
	await open(page, request, true);
	await expect(toggle(page)).toHaveAttribute('aria-expanded', 'true');
	await expect(card(page).getByRole('button', { name: /Look for possible matches/ })).toBeVisible();

	await toggle(page).click();
	await expect(toggle(page)).toHaveAttribute('aria-expanded', 'false');
	await expect(page.getByTestId('item-sources-summary')).toHaveText('Linked at TMDB');
	await expect(card(page).getByRole('button', { name: /Look for possible matches/ })).toBeHidden();

	await page.reload();
	await expect(toggle(page)).toHaveAttribute('aria-expanded', 'false');
	await toggle(page).click();
	await expect(toggle(page)).toHaveAttribute('aria-expanded', 'true');
	await expect(page.getByTestId('item-sources-summary')).toHaveCount(0);
});

test('says so when nothing is linked', async ({ page, request }) => {
	test.setTimeout(120_000);
	await open(page, request, false);
	await toggle(page).click();
	await expect(page.getByTestId('item-sources-summary')).toHaveText('Not linked to a record yet');
});

test('sits below Connected to', async ({ page, request }) => {
	test.setTimeout(120_000);
	await open(page, request, true);
	const connected = await page.getByText('Connected to', { exact: true }).boundingBox();
	const sources = await card(page).boundingBox();
	expect(connected).not.toBeNull();
	expect(sources).not.toBeNull();
	expect(sources!.y).toBeGreaterThan(connected!.y);
});

test('opens itself for a review asked for in the address', async ({ page, request }) => {
	test.setTimeout(120_000);
	const item = await open(page, request, true);
	await toggle(page).click();
	await expect(toggle(page)).toHaveAttribute('aria-expanded', 'false');

	await page.goto(`/items/${item.id}?enrich=tmdb`);
	await expect(toggle(page)).toHaveAttribute('aria-expanded', 'true');
});
