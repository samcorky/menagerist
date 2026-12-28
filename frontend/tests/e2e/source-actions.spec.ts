import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * An item's source actions say what each does and come in the order the item needs them, and a
 * possible match can be linked and enriched in one press (#1792). The sources are answered by the
 * page.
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
				external_id: `${provider}-1`,
				kind: 'person',
				fetched_at: '2026-12-05T12:00:00Z',
				applied_at: null
			}
		: null,
	attribution: null,
	website: null,
	gave: [],
	search_hint: null
});

const record = (id: string) => ({
	external_id: id,
	title: 'Dimitri Andreas',
	details: ['Acting'],
	image_url: null,
	url: null,
	item_ids: [],
	edition_item_ids: []
});

async function shot(page: Page, name: string) {
	if (!process.env.SHOTS_DIR) return;
	const where = process.env.SHOTS_PHONE ? 'phone' : 'desktop';
	await page.screenshot({ path: `${process.env.SHOTS_DIR}/${name}-${where}.png` });
}

async function open(page: Page, request: Parameters<typeof makeItem>[0], shown: unknown[]) {
	if (process.env.SHOTS_PHONE) await page.setViewportSize({ width: 360, height: 740 });
	const type = await makeItemType(request, uniqueName('Person'));
	const item = await makeItem(request, 'Dimitri Andreas', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) => route.fulfill({ json: shown }));
	await page.route('**/enrichment/items/*/suggestions', (route) => route.fulfill({ json: [] }));
	await page.goto(`/items/${item.id}`);
	const next = page.getByRole('list', { name: 'What to do next' });
	await expect(next).toBeVisible();
	return next;
}

test('with nothing linked, looking for a match leads and each action says what it does', async ({
	page,
	request
}) => {
	const next = await open(page, request, [source('tmdb', 'TMDB', false)]);

	const buttons = next.getByRole('button');
	await expect(buttons).toHaveText(['Look for possible matches', 'Enrich']);
	await expect(buttons.first()).toHaveAccessibleDescription('Search your sources by name');
	await expect(buttons.nth(1)).toHaveAccessibleDescription(
		'Links where an id the item holds, such as an ISBN, settles it, then fills empty fields'
	);
	await page.getByTestId('item-sources').scrollIntoViewIfNeeded();
	await shot(page, 'actions-unlinked');
});

test('once linked, Enrich leads, then filling in from all and looking', async ({
	page,
	request
}) => {
	const next = await open(page, request, [
		source('tmdb', 'TMDB', true),
		source('wikidata', 'Wikidata', true),
		source('openlibrary', 'Open Library', false)
	]);

	const buttons = next.getByRole('button');
	await expect(buttons).toHaveText([
		'Enrich',
		'Fill in from all sources',
		'Look for possible matches'
	]);
	await expect(buttons.first()).toHaveAccessibleDescription(
		'Fills empty fields from your linked sources'
	);
	await expect(buttons.nth(1)).toHaveAccessibleDescription(
		'Choose each field from every linked source'
	);
	await expect(buttons.nth(2)).toHaveAccessibleDescription('Search your other sources by name');
	await page.getByTestId('item-sources').scrollIntoViewIfNeeded();
	await shot(page, 'actions-linked');
});

test('Link and enrich links a possible match, then fills the item in with Undo', async ({
	page,
	request
}) => {
	await page.route('**/enrichment/items/*/possibilities', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'person',
					kind_label: 'People',
					type_ids: [],
					records: [record('11'), record('12')],
					failure: null,
					has_more: false
				}
			]
		})
	);
	let answerLink!: () => void;
	const linkHeld = new Promise<void>((done) => (answerLink = done));
	const asked: string[] = [];
	await page.route('**/enrichment/items/*/links/*', async (route) => {
		asked.push('link');
		await linkHeld;
		return route.fulfill({
			json: {
				external_id: '11',
				kind: 'person',
				fetched_at: '2026-12-05T12:00:00Z',
				applied_at: null
			}
		});
	});
	await page.route('**/enrichment/items/*/enrich', (route) => {
		asked.push('enrich');
		return route.fulfill({
			json: {
				outcome: 'filled',
				linked: [],
				applied: ['born', 'known_for'],
				skipped: [],
				filled_by: { tmdb: 2 },
				review: {},
				group_id: '00000000-0000-7000-8000-0000000000a1'
			}
		});
	});
	const next = await open(page, request, [source('tmdb', 'TMDB', false)]);
	await next.getByRole('button', { name: 'Look for possible matches' }).click();

	const section = page.getByRole('region', { name: 'Possible matches at TMDB' });
	const both = section.getByRole('button', { name: 'Link and enrich Dimitri Andreas at TMDB' });
	await expect(both).toHaveCount(2);
	await both.first().click();
	// The pressed button shows the work; the rest wait.
	await expect(both.first()).toHaveText('Linking and enriching…');
	await expect(both.nth(1)).toBeDisabled();
	await expect(
		section.getByRole('button', { name: /^Link Dimitri Andreas/ }).first()
	).toBeDisabled();
	// Enrich waits too, so the item is not enriched twice at once.
	await expect(next.getByRole('button', { name: 'Enrich', exact: true })).toHaveAttribute(
		'aria-disabled',
		'true'
	);
	await shot(page, 'link-and-enrich');
	answerLink();

	await expect(page.getByRole('button', { name: 'Undo' })).toBeVisible();
	await expect(section).toHaveCount(0);
	expect(asked).toEqual(['link', 'enrich']);
});
