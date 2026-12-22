import type { Page } from '@playwright/test';
import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Share on an item, a collection and the items list: the device's share sheet where the browser has one,
 * otherwise the link is copied. Headless Chromium on Linux has no share sheet, so the copy path
 * is the default here and the native one is stood in for.
 */
const { makeItem, makeCollection, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

/** Stands in for the browser's share sheet and records what it was given. */
async function stubShareSheet(page: Page) {
	await page.addInitScript(() => {
		const shared: { title?: string; url?: string }[] = [];
		(window as unknown as { shared: typeof shared }).shared = shared;
		navigator.share = async (data) => {
			shared.push({ title: data?.title, url: data?.url });
		};
	});
}

const sharedLinks = (page: Page) =>
	page.evaluate(
		() => (window as unknown as { shared?: { title?: string; url?: string }[] }).shared ?? []
	);

test.describe('without a share sheet', () => {
	test.beforeEach(({ context }) => context.grantPermissions(['clipboard-read', 'clipboard-write']));

	test('Share on an item copies its address', async ({ page, request }) => {
		const item = await makeItem(request, uniqueName('Share item'));
		await page.goto(`/items/${item.id}`);
		await page.getByRole('button', { name: 'Share' }).click();

		await expect(page.getByText('Link copied')).toBeVisible();
		const copied = await page.evaluate(() => navigator.clipboard.readText());
		expect(copied).toBe(new URL(`/items/${item.id}`, page.url()).href);
	});

	test('Share on a collection copies its address', async ({ page, request }) => {
		const collection = await makeCollection(request, uniqueName('Share collection'));
		await page.goto(`/collections/${collection.id}`);
		await expect(page.getByRole('heading', { name: collection.name })).toBeVisible();
		await page.getByRole('button', { name: 'Share' }).click();

		await expect(page.getByText('Link copied')).toBeVisible();
		const copied = await page.evaluate(() => navigator.clipboard.readText());
		expect(copied).toBe(page.url());
	});
});

test.describe('a narrowed view', () => {
	test.beforeEach(({ context }) => context.grantPermissions(['clipboard-read', 'clipboard-write']));

	test('Share on the items list copies the search as it stands', async ({ page, request }) => {
		const item = await makeItem(request, uniqueName('Share list'));
		await page.goto(`/items?q=${encodeURIComponent(item.name)}`);
		await expect(page.getByText(item.name).first()).toBeVisible();
		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await page.screenshot({ path: `${shots}/share-list-desktop.png` });
			await page.setViewportSize({ width: 390, height: 800 });
			await page.screenshot({ path: `${shots}/share-list-phone.png` });
			await page.setViewportSize({ width: 1280, height: 720 });
		}
		await page.getByRole('button', { name: 'Share' }).click();

		await expect(page.getByText('Link copied')).toBeVisible();
		const copied = await page.evaluate(() => navigator.clipboard.readText());
		expect(copied).toBe(page.url());
		expect(new URL(copied).searchParams.get('q')).toBe(item.name);
	});

	test('Share on a collection keeps the search on screen', async ({ page, request }) => {
		const collection = await makeCollection(request, uniqueName('Share narrowed'));
		await page.goto(`/collections/${collection.id}?q=zebra`);
		await expect(page.getByRole('heading', { name: collection.name })).toBeVisible();
		await page.getByRole('button', { name: 'Share' }).click();

		await expect(page.getByText('Link copied')).toBeVisible();
		const copied = await page.evaluate(() => navigator.clipboard.readText());
		expect(new URL(copied).searchParams.get('q')).toBe('zebra');
		expect(copied).toBe(page.url());
	});
});

test.describe('with a share sheet', () => {
	test('Share on an item hands its name and address to it', async ({ page, request }) => {
		await stubShareSheet(page);
		const item = await makeItem(request, uniqueName('Sheet item'));
		await page.goto(`/items/${item.id}`);
		await page.getByRole('button', { name: 'Share' }).click();

		await expect
			.poll(() => sharedLinks(page))
			.toEqual([{ title: item.name, url: new URL(`/items/${item.id}`, page.url()).href }]);
		// The sheet is its own confirmation, so there is no toast on top of it.
		await expect(page.getByText('Link copied')).toHaveCount(0);
	});

	test('Share on a collection hands its name and address to it', async ({ page, request }) => {
		await stubShareSheet(page);
		const collection = await makeCollection(request, uniqueName('Sheet collection'));
		await page.goto(`/collections/${collection.id}`);
		await expect(page.getByRole('heading', { name: collection.name })).toBeVisible();
		await page.getByRole('button', { name: 'Share' }).click();

		await expect
			.poll(() => sharedLinks(page))
			.toEqual([{ title: collection.name, url: page.url() }]);
	});
});

test.describe('the share mark follows the device', () => {
	const IPHONE =
		'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';

	test('an item shows the three dots here and the box and arrow on an iPhone', async ({
		browser,
		page,
		request
	}) => {
		const item = await makeItem(request, uniqueName('Share mark'));
		await page.goto(`/items/${item.id}`);
		await expect(
			page.getByRole('button', { name: 'Share' }).locator('svg.lucide-share-2')
		).toBeVisible();

		const context = await browser.newContext({
			userAgent: IPHONE,
			storageState: await page.context().storageState()
		});
		const phone = await context.newPage();
		await phone.goto(`/items/${item.id}`);
		await expect(
			phone.getByRole('button', { name: 'Share' }).locator('svg.lucide-share')
		).toBeVisible();
		await context.close();
	});

	test('a collection shows the same mark', async ({ page, request }) => {
		const collection = await makeCollection(request, uniqueName('Share mark collection'));
		await page.goto(`/collections/${collection.id}`);
		await expect(
			page.getByRole('button', { name: 'Share' }).locator('svg.lucide-share-2')
		).toBeVisible();
	});
});
