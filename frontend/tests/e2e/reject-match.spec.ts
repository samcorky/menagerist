import { expect, test, type APIRequestContext, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Ruling a record out in the link search: "Not a match" on the look at a record keeps it out of
 * the results for that item, and "Offer again" takes it back. The source's search is answered by
 * the page; the rejections are kept by the real server.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const records = [
	{
		external_id: '11',
		title: 'Dimitri Andreas',
		details: ['Actor', 'Known for Dune'],
		image_url: null,
		url: 'https://www.themoviedb.org/person/11'
	},
	{
		external_id: '12',
		title: 'Dimitri Andreas',
		details: ['Writer', 'Known for Letters'],
		image_url: null,
		url: 'https://www.themoviedb.org/person/12'
	}
];

async function openDialog(page: Page, request: APIRequestContext) {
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
	await page.route('**/enrichment/items/*/search', (route) =>
		route.fulfill({
			json: { records: records.map((record) => ({ record, other_items: 0 })), has_more: false }
		})
	);
	await page.route('**/enrichment/sources/tmdb/kinds/person/records/*/lookup', (route) =>
		route.fulfill({ json: { record: records[0], summary: null, related: [] } })
	);
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: /Link to a record at TMDB/ }).click();
	return { dialog: page.getByRole('dialog'), item };
}

test('a record ruled out is kept for the item and can be offered again', async ({
	page,
	request
}) => {
	const { dialog, item } = await openDialog(page, request);
	await dialog.getByRole('button', { name: 'Choose Dimitri Andreas' }).first().click();
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/not-a-match.png` });
	}

	await dialog.getByRole('button', { name: 'Not a match' }).click();

	// Back at the results without it, and the item keeps it somewhere it can be undone.
	await expect(dialog.getByRole('button', { name: 'Choose Dimitri Andreas' })).toHaveCount(1);
	await dialog.getByText('Ruled out for this item (1)').click();
	await expect(dialog.getByRole('button', { name: 'Offer Dimitri Andreas again' })).toBeVisible();
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/ruled-out.png` });
	}
	const kept = await request.get(`/api/v1/enrichment/items/${item.id}/rejections`);
	expect(await kept.json()).toMatchObject([
		{ provider: 'tmdb', external_id: '11', title: 'Dimitri Andreas', detail: 'Actor' }
	]);

	await dialog.getByRole('button', { name: 'Offer Dimitri Andreas again' }).click();

	await expect(dialog.getByRole('button', { name: 'Choose Dimitri Andreas' })).toHaveCount(2);
	await expect(dialog.getByText(/Ruled out for this item/)).toBeHidden();
	const gone = await request.get(`/api/v1/enrichment/items/${item.id}/rejections`);
	expect(await gone.json()).toEqual([]);
});
