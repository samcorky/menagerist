import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A matched item with no picture of its own shows its source's picture, live and credited (#1082).
 * The source is answered by mocks; the item is real.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	await cleanUp(request);
});

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
	'base64'
);

async function matched(
	page: import('./fixtures').Page,
	request: import('@playwright/test').APIRequestContext,
	image: string | null
) {
	const type = await makeItemType(request, uniqueName('Film'));
	const film = await makeItem(request, 'Back to the Future', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					link: {
						external_id: '105',
						kind: 'movie',
						fetched_at: '2026-12-05T12:00:00Z',
						applied_at: null
					},
					attribution: null,
					website: null,
					gave: [],
					search_hint: null
				}
			]
		})
	);
	await page.route('**/api/v1/enrichment/providers/tmdb/images/poster.jpg', (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/105/lookup', (route) =>
		route.fulfill({
			json: {
				provider: 'tmdb',
				provider_label: 'TMDB',
				kind: 'movie',
				kind_label: 'Films',
				record: {
					external_id: '105',
					title: 'Back to the Future',
					details: ['1985'],
					image_url: image,
					url: 'https://www.themoviedb.org/movie/105',
					item_ids: [film.id],
					edition_item_ids: []
				},
				summary: null,
				type_ids: [type.id],
				pictures: [],
				groups: []
			}
		})
	);
	return film;
}

test("a matched item with no picture shows its source's, credited to the source", async ({
	page,
	request
}) => {
	const film = await matched(page, request, '/api/v1/enrichment/providers/tmdb/images/poster.jpg');
	await page.goto(`/items/${film.id}`);

	const figure = page.getByTestId('source-picture');
	await expect(figure).toBeVisible();
	await expect(figure.getByRole('link', { name: 'TMDB' })).toHaveAttribute(
		'href',
		'https://www.themoviedb.org/movie/105'
	);
	await expect(page.getByTestId('cover-placeholder')).toContainText('Add a photo');
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-picture-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-picture-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('an item whose source has no picture keeps its type icon', async ({ page, request }) => {
	const film = await matched(page, request, null);
	await page.goto(`/items/${film.id}`);

	await expect(page.getByTestId('cover-placeholder')).toBeVisible();
	await expect(page.getByTestId('source-picture')).toHaveCount(0);
});

test('a card in the items list shows the live picture, marked with its source', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const film = await makeItem(request, 'Back to the Future', type.slug);
	await page.route('**/api/v1/enrichment/providers/tmdb/images/poster.jpg', (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	// The match is made through a real source in use; here the list answers with its picture.
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === film.id
					? {
							...item,
							source_picture: {
								provider: 'tmdb',
								ref: 'poster.jpg',
								url: '/api/v1/enrichment/providers/tmdb/images/poster.jpg'
							}
						}
					: item
			)
		});
	});
	await page.goto('/items');

	const card = page.getByRole('link', { name: /Back to the Future/ }).first();
	await expect(card.locator('img[src$="/images/poster.jpg"]')).toBeVisible();
	await expect(card.getByTestId('source-picture-mark')).toBeVisible();
});
