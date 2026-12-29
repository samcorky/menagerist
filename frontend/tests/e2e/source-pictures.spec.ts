import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The pictures a matched item's sources have for it, offered to be kept as its own (#1205). The
 * sources and their pictures are answered by mocks; the item, its media and the page are real.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
	'base64'
);
const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

type Page = import('./fixtures').Page;

async function mockSources(page: Page) {
	const saved: Record<string, unknown>[] = [];
	const provider = (key: string, label: string, saveable: boolean) => ({
		key,
		label,
		needs_api_key: false,
		kinds: [{ key: 'movie', label: 'Films' }],
		attribution: null,
		website: null,
		pictures_saveable: saveable
	});
	await page.route('**/api/v1/enrichment/sources', (route) =>
		route.fulfill({ json: [provider('tmdb', 'TMDB', true), provider('locked', 'Locked', false)] })
	);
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
	await page.route('**/api/v1/enrichment/sources/*/images/*', (route) =>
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
					image_url: '/api/v1/enrichment/sources/tmdb/images/poster.jpg',
					url: 'https://www.themoviedb.org/movie/105',
					item_ids: [],
					edition_item_ids: []
				},
				summary: null,
				type_ids: [],
				pictures: [
					{
						provider: 'locked',
						provider_label: 'Locked',
						kind: 'movie',
						external_id: 'x',
						image_url: '/api/v1/enrichment/sources/locked/images/other.jpg',
						url: null
					}
				],
				groups: []
			}
		})
	);
	await page.route('**/api/v1/enrichment/items/*/pictures', async (route) => {
		saved.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			json: { asset_id: '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20' }
		});
	});
	return saved;
}

async function withItem(request: APIRequestContext) {
	const type = await makeItemType(request, uniqueName('Film'));
	return makeItem(request, 'Back to the Future', type.slug);
}

const section = (page: Page) => page.getByTestId('source-pictures');

test('each matched source offers its pictures, with a badge, and a locked one warns first', async ({
	page,
	request
}) => {
	const saved = await mockSources(page);
	const item = await withItem(request);
	await page.goto(`/items/${item.id}`);

	await expect(section(page)).toBeVisible();
	await expect(page.getByTestId('source-picture-card')).toHaveCount(2);
	const tmdb = page.getByTestId('source-picture-card').filter({ hasText: 'TMDB' });
	await expect(tmdb.getByRole('button', { name: 'Use as cover' })).toBeVisible();
	const locked = page.getByTestId('source-picture-card').filter({ hasText: 'Locked' });
	await expect(locked.getByText("Its terms don't allow saving")).toBeVisible();
	await locked.getByRole('button', { name: 'Use as cover' }).click();
	const warning = page.getByRole('alertdialog').or(page.getByRole('dialog'));
	await expect(warning).toContainText("Locked's terms don't allow saving its pictures");
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-pictures-warning.png` });
	}
	await warning.getByRole('button', { name: 'Cancel' }).click();
	await expect(warning).toHaveCount(0);
	if (process.env.SHOTS_DIR) {
		await section(page).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-pictures-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await section(page).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/source-pictures-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await tmdb.getByRole('button', { name: 'Use as cover' }).click();
	await expect(page.getByText('Kept as the cover')).toBeVisible();
	expect(saved).toEqual([{ provider: 'tmdb', ref: 'poster.jpg', field_key: null, as_cover: true }]);
});

test('a picture its source cannot serve is not offered', async ({ page, request }) => {
	await mockSources(page);
	// Registered after the mock's, so it answers first: the locked source has no photo to give.
	await page.route('**/api/v1/enrichment/sources/*/images/*', (route) =>
		route.request().url().includes('/sources/locked/')
			? route.fulfill({ status: 404, json: { title: 'Not found' } })
			: route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	const item = await withItem(request);
	await page.goto(`/items/${item.id}`);

	await expect(page.getByTestId('source-picture-card')).toHaveCount(1);
	await expect(page.getByTestId('source-picture-card').filter({ hasText: 'Locked' })).toHaveCount(
		0
	);
});

test('a picture is added to the photos without being made the cover', async ({ page, request }) => {
	const saved = await mockSources(page);
	const item = await withItem(request);
	await page.goto(`/items/${item.id}`);
	const tmdb = page.getByTestId('source-picture-card').filter({ hasText: 'TMDB' });

	await tmdb.getByRole('button', { name: /More ways to keep/ }).click();
	await page.getByRole('menuitem', { name: 'Add to Photos' }).click();

	await expect(page.getByText('Added to Photos')).toBeVisible();
	expect(saved).toEqual([
		{ provider: 'tmdb', ref: 'poster.jpg', field_key: null, as_cover: false }
	]);
});

test('the section starts shut when the item has a cover, and opens on request', async ({
	page,
	request
}) => {
	await mockSources(page);
	const item = await withItem(request);
	const res = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: { name: 'mine.jpg', mimeType: 'image/jpeg', buffer: picture('cover-landscape.jpg') },
			target_type: 'node',
			target_id: item.id,
			attribute_key: 'cover'
		}
	});
	expect(res.status(), await res.text()).toBeLessThan(300);
	await page.goto(`/items/${item.id}`);

	const toggle = page.getByTestId('source-pictures-toggle');
	await expect(toggle).toContainText('From your sources (2)');
	await expect(page.getByTestId('source-picture-card').first()).toBeHidden();
	await toggle.click();
	await expect(page.getByTestId('source-picture-card').first()).toBeVisible();
	await expect(page.getByTestId('source-picture-card')).toHaveCount(2);
});

test('a picture the item already holds a copy of is marked saved, and its file says where from', async ({
	page,
	request
}) => {
	await mockSources(page);
	const item = await withItem(request);
	const file = {
		id: '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21',
		filename: 'TMDB poster.jpg',
		content_type: 'image/jpeg',
		size: 2048,
		sha256: 'a'.repeat(64),
		status: 'attached',
		content_url: '/api/v1/enrichment/sources/tmdb/images/poster.jpg',
		thumbnail_url: null,
		thumbnail_width: null,
		thumbnail_height: null,
		source_provider: 'tmdb',
		source_ref: 'poster.jpg',
		created_at: '2026-12-07T10:00:00Z',
		updated_at: '2026-12-07T10:00:00Z',
		attribute_key: null,
		field_key: null
	};
	await page.route('**/api/v1/nodes/*/media', (route) => route.fulfill({ json: [file] }));
	await page.goto(`/items/${item.id}`);

	await expect(page.getByTestId('file-source')).toHaveText('From TMDB');
	const tmdb = page.getByTestId('source-picture-card').filter({ hasText: 'TMDB' });
	await page.getByTestId('source-pictures-toggle').click();
	await expect(tmdb.getByText('Saved')).toBeVisible();
	await expect(tmdb.getByRole('button', { name: 'Use as cover' })).toHaveCount(0);
});

test("a locked source's picture is kept once the warning is accepted", async ({
	page,
	request
}) => {
	const saved = await mockSources(page);
	const item = await withItem(request);
	await page.goto(`/items/${item.id}`);
	const locked = page.getByTestId('source-picture-card').filter({ hasText: 'Locked' });

	await locked.getByRole('button', { name: 'Use as cover' }).click();
	await page.getByRole('button', { name: 'Keep a copy' }).click();

	await expect(page.getByText('Kept as the cover')).toBeVisible();
	expect(saved).toEqual([
		{ provider: 'locked', ref: 'other.jpg', field_key: null, as_cover: true }
	]);
});
