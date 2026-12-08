import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A matched item with no picture of its own shows its source's picture, live and credited (#1082).
 * The source is answered by mocks; the item is real.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();

const kindIds: string[] = [];

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const id of kindIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
	'base64'
);

/** Have the list route (which the item page asks too) name the picture an item shows. */
async function listShows(page: import('./fixtures').Page, id: string, url: string | null) {
	if (!url) return;
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === id ? { ...item, source_picture: { provider: 'tmdb', ref: 'x', url } } : item
			)
		});
	});
}

async function matched(
	page: import('./fixtures').Page,
	request: import('@playwright/test').APIRequestContext,
	image: string | null,
	// What the list route says the item shows: the record's own picture unless told otherwise, and
	// `false` for a list that shows none.
	listed?: string | null | false
) {
	const type = await makeItemType(request, uniqueName('Film'));
	const film = await makeItem(request, uniqueName('Back to the Future'), type.slug);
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
	await page.route(/\/api\/v1\/enrichment\/providers\/tmdb\/images\/poster\.jpg(\?.*)?$/, (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	if (listed !== false) await listShows(page, film.id, listed ?? image);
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
	// The page shows it big, so it asks for the source's larger version once it knows the record.
	await expect(figure.locator('img')).toHaveAttribute('src', /images\/poster\.jpg\?size=large$/);
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-picture-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-picture-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test("the page shows the picture the list shows, even when the record's own has since changed", async ({
	page,
	request
}) => {
	const shown = '/api/v1/enrichment/providers/tmdb/images/poster.jpg';
	const film = await matched(
		page,
		request,
		'/api/v1/enrichment/providers/tmdb/images/newer.jpg',
		shown
	);
	await page.goto(`/items/${film.id}`);

	const figure = page.getByTestId('source-picture');
	await expect(figure.locator('img')).toHaveAttribute('src', /images\/poster\.jpg\?size=large$/);
	await expect(figure.getByRole('link', { name: 'TMDB' })).toBeVisible();
});

test('an item the list shows no picture for shows none on its page either', async ({
	page,
	request
}) => {
	const film = await matched(
		page,
		request,
		'/api/v1/enrichment/providers/tmdb/images/poster.jpg',
		false
	);
	await page.goto(`/items/${film.id}`);

	await expect(page.getByTestId('cover-placeholder')).toBeVisible();
	await expect(page.getByTestId('source-picture')).toHaveCount(0);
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
	const film = await makeItem(request, uniqueName('Back to the Future'), type.slug);
	await page.route(/\/api\/v1\/enrichment\/providers\/tmdb\/images\/poster\.jpg(\?.*)?$/, (route) =>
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

	const card = page.getByRole('link', { name: film.name }).first();
	await expect(card.locator('img[src$="/images/poster.jpg"]')).toBeVisible();
	await expect(card.getByTestId('source-picture-mark')).toBeVisible();
	if (process.env.SHOTS_DIR) {
		await page.waitForTimeout(600);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-picture-card.png` });
	}
});

test("a connection card shows the other item's live picture, marked with its source", async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const book = await makeItem(request, uniqueName('Coraline'), type.slug);
	const author = await makeItem(request, uniqueName('Neil Gaiman'), type.slug);
	const label = uniqueName('Wrote');
	const created = await request.post('/api/v1/edge-types', {
		data: { slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'), label, directional: true }
	});
	expect(created.status(), await created.text()).toBe(201);
	const kind = (await created.json()) as { id: string; slug: string };
	kindIds.push(kind.id);
	const edge = await request.post('/api/v1/edges', {
		data: { source_id: author.id, target_id: book.id, type: kind.slug }
	});
	expect(edge.status(), await edge.text()).toBe(201);
	await page.route(/\/api\/v1\/enrichment\/providers\/tmdb\/images\/poster\.jpg(\?.*)?$/, (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === book.id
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
	await page.goto(`/items/${author.id}`);

	const card = page.getByTestId('connection-card').filter({ hasText: 'Coraline' });
	await expect(card.locator('img[src$="/images/poster.jpg"]')).toBeVisible();
	await expect(card.getByTestId('source-picture-mark')).toBeVisible();
	if (process.env.SHOTS_DIR) {
		await page.waitForTimeout(600);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-picture-connection.png` });
	}
});

test('a card whose source picture cannot be served shows the type icon instead', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const person = await makeItem(request, uniqueName('Neil Gaiman'), type.slug);
	await page.route('**/api/v1/enrichment/providers/openlibrary/images/*', (route) =>
		route.fulfill({ status: 404, json: { title: 'Not found' } })
	);
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === person.id
					? {
							...item,
							source_picture: {
								provider: 'openlibrary',
								ref: 'OL1A',
								url: '/api/v1/enrichment/providers/openlibrary/images/OL1A'
							}
						}
					: item
			)
		});
	});
	await page.goto('/items');

	const card = page.getByRole('link', { name: person.name }).first();
	await expect(card).toBeVisible();
	await expect(card.getByTestId('source-picture-mark')).toHaveCount(0);
	await expect(card.locator('img')).toHaveCount(0);
});

test('opening an item from a card keeps its picture on screen while the page loads', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const person = await makeItem(request, uniqueName('Arnold Schwarzenegger'), type.slug);
	await page.route(/\/api\/v1\/enrichment\/providers\/tmdb\/images\/poster\.jpg(\?.*)?$/, (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === person.id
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
	// The page's own lookups are held back, so only what the card knew can be on screen.
	await page.route('**/enrichment/items/*/sources', () => new Promise(() => {}));
	await page.goto('/items');

	await page.getByRole('link', { name: person.name }).first().click();

	await expect(page.getByTestId('source-picture')).toBeVisible();
	// The card's picture stays up underneath; the larger one fades in over it once loaded.
	const images = page.getByTestId('source-picture').locator('img');
	await expect(images.first()).toHaveAttribute('src', /images\/poster\.jpg$/);
	await expect(images.last()).toHaveAttribute('src', /images\/poster\.jpg\?size=large$/);
	await expect(images.last()).toHaveCSS('opacity', '1');
});

test('a type that turns the source picture off keeps its icon on cards and its page', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const turned = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			settings: { source_picture: false }
		}
	});
	expect(turned.status(), await turned.text()).toBe(200);
	const person = await makeItem(request, uniqueName('Arnold Schwarzenegger'), type.slug);
	await page.route(/\/api\/v1\/enrichment\/providers\/tmdb\/images\/poster\.jpg(\?.*)?$/, (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === person.id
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

	const card = page.getByRole('link', { name: person.name }).first();
	await expect(card).toBeVisible();
	await expect(card.locator('img')).toHaveCount(0);
	await expect(card.getByTestId('source-picture-mark')).toHaveCount(0);

	await card.click();
	await expect(page.getByTestId('cover-placeholder')).toBeVisible();
	await expect(page.getByTestId('source-picture')).toHaveCount(0);
});

test('opening an item from a card keeps its picture up, and never shows a loading state, on a slow connection', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const person = await makeItem(request, uniqueName('Arnold Schwarzenegger'), type.slug);
	const seen = new Set<string>();
	await page.route(/\/enrichment\/providers\/tmdb\/images\//, async (route) => {
		const url = route.request().url();
		// The browser's cache answers a picture it has already fetched at once.
		if (!seen.has(url)) await new Promise((resolve) => setTimeout(resolve, 150));
		seen.add(url);
		await route.fulfill({ body: PIXEL, contentType: 'image/png' });
	});
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((item) =>
				item.id === person.id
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
	// The page's own lookups are slow, as on a slow connection.
	for (const pattern of [
		/\/media\?/,
		/\/enrichment\/items\/[^/]+\/sources/,
		/\/nodes\/[0-9a-f-]+$/
	]) {
		await page.route(pattern, async (route) => {
			await new Promise((resolve) => setTimeout(resolve, 700));
			await route.continue();
		});
	}
	await page.goto('/items');
	const card = page.getByRole('link', { name: person.name }).first();
	await expect(card.locator('img')).toBeVisible();
	await page.evaluate(() => {
		const frames: { showing: boolean; loading: boolean }[] = [];
		(window as unknown as { __frames: typeof frames }).__frames = frames;
		const tick = () => {
			const cover = document.querySelector('[data-testid="item-cover"]');
			if (cover) {
				frames.push({
					// Whether a loaded picture is showing in this frame, and a loading state is.
					showing: [...cover.querySelectorAll('img')].some((i) => i.complete && i.naturalWidth > 0),
					loading: cover.querySelector('[data-testid="cover-loading"]') !== null
				});
			}
			requestAnimationFrame(tick);
		};
		requestAnimationFrame(tick);
	});

	await card.click();
	await expect(page.getByTestId('source-picture')).toBeVisible();
	await page.waitForTimeout(1500);

	const frames = await page.evaluate(
		() => (window as unknown as { __frames: { showing: boolean; loading: boolean }[] }).__frames
	);
	expect(frames.length).toBeGreaterThan(20);
	// The loading state never takes the picture's place.
	expect(frames.filter((frame) => frame.loading)).toEqual([]);
	// The picture is handed from the page that was loading to the one that has loaded, which can
	// take a single frame to draw; more than that is a flash.
	expect(frames.filter((frame) => !frame.showing).length).toBeLessThanOrEqual(2);
});
