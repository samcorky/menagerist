import type { APIRequestContext, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A name alone cannot settle a match, so the item's Sources card offers the records that share it
 * for the person to judge: link one, or say it is not a match. The sources are answered by the
 * page; the rejections are kept by the real server.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const record = (id: string, kind: string) => ({
	external_id: id,
	title: 'Dimitri Andreas',
	details: [kind, 'Known for Dune'],
	image_url: null,
	url: `https://www.themoviedb.org/person/${id}`,
	item_ids: [],
	edition_item_ids: [],
	agrees: ''
});

async function withPossibleMatches(
	page: Page,
	request: APIRequestContext,
	records = [record('11', 'Acting'), record('12', 'Writing')]
) {
	const type = await makeItemType(request, uniqueName('Person'));
	const item = await makeItem(request, 'Dimitri Andreas', type.slug);
	const saved = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: { sources: [{ provider: 'tmdb', kind: 'person' }] }
	});
	expect(saved.ok()).toBe(true);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'person',
					kind_label: 'People',
					link: null,
					attribution: null,
					website: null,
					gave: [],
					search_hint: null
				}
			]
		})
	);
	await page.route('**/enrichment/items/*/possibilities', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'person',
					kind_label: 'People',
					type_ids: [type.id],
					records,
					failure: null,
					has_more: false
				}
			]
		})
	);
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Look for possible matches' }).click();
	return item;
}

test('a possible match can be ruled out from the item', async ({ page, request }) => {
	const item = await withPossibleMatches(page, request);

	const section = page.getByRole('region', { name: 'Possible matches at TMDB' });
	await expect(section.getByRole('button', { name: /^Link Dimitri Andreas/ })).toHaveCount(2);
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/possibilities.png` });
	}

	await section
		.getByRole('button', { name: 'Dimitri Andreas at TMDB is not a match' })
		.first()
		.click();

	await expect(section.getByRole('button', { name: /^Link Dimitri Andreas/ })).toHaveCount(1);
	const kept = await request.get(`/api/v1/enrichment/items/${item.id}/rejections`);
	expect(await kept.json()).toMatchObject([{ provider: 'tmdb', external_id: '11' }]);
});

test('the arrow key goes to the results in the dialog, not the possible matches behind it', async ({
	page,
	request
}) => {
	await withPossibleMatches(page, request);
	await page.route('**/enrichment/items/*/search', (route) =>
		route.fulfill({
			json: { records: [{ record: record('21', 'Acting'), other_items: 0 }], has_more: false }
		})
	);
	const section = page.getByRole('region', { name: 'Possible matches at TMDB' });
	await expect(section.getByRole('button', { name: /^Link Dimitri Andreas/ })).toHaveCount(2);

	await page.getByRole('button', { name: 'Link to a record at TMDB' }).click();
	const dialog = page.getByRole('dialog');
	const choice = dialog.getByRole('button', { name: 'Choose Dimitri Andreas at TMDB' });
	await expect(choice).toBeVisible();
	await dialog.getByRole('searchbox').focus();
	await page.keyboard.press('ArrowDown');
	await expect(choice).toBeFocused();
});

test('a possible match another source backs says so (#1782)', async ({ page, request }) => {
	await withPossibleMatches(page, request, [
		{ ...record('12', 'Writing'), agrees: 'Wikidata agrees: IMDb nm0000005' },
		record('11', 'Acting')
	]);

	const section = page.getByRole('region', { name: 'Possible matches at TMDB' });
	await expect(section.getByTestId('agrees')).toHaveText(['Wikidata agrees: IMDb nm0000005']);
	const dir = process.env.SHOTS_DIR;
	if (dir) {
		await section.scrollIntoViewIfNeeded();
		await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
		await page.screenshot({ path: `${dir}/agrees-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		// Centred, clear of the item's action bar.
		await section.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await page.screenshot({ path: `${dir}/agrees-phone.png` });
	}
});

test('ruling out a record asks again, so a line it backed goes with it', async ({
	page,
	request
}) => {
	const records = [
		{ ...record('12', 'Writing'), agrees: 'Wikidata agrees: IMDb nm0000005' },
		record('11', 'Acting')
	];
	await withPossibleMatches(page, request, records);
	const section = page.getByRole('region', { name: 'Possible matches at TMDB' });
	await expect(section.getByTestId('agrees')).toHaveCount(1);

	// What the server answers once the backing record is ruled out.
	records.splice(0, records.length, record('12', 'Writing'));
	await section
		.getByRole('button', { name: 'Dimitri Andreas at TMDB is not a match' })
		.last()
		.click();

	await expect(section.getByTestId('agrees')).toHaveCount(0);
	await expect(section.getByRole('button', { name: /^Link Dimitri Andreas/ })).toHaveCount(1);
});
