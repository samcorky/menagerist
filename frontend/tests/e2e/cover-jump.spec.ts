import { expect, test } from './fixtures';
import type { Page } from '@playwright/test';
import { ownedData, uniqueName } from './helpers';

/**
 * The cover on an item's page holds the space it will fill from the moment the page opens, so
 * nothing below it moves while the picture loads. A card already knows the picture's shape, and
 * the page uses it.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

// A 60x90 (two by three) red PNG, which is not the three by four the loading state used to guess.
const RED = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAADwAAABaCAIAAABrM6JiAAAAb0lEQVR4nO3OQQnAQBAAsZVTEfXPyToP/ewUAhGQOe/zO7M+kA6TlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpj1wYf0BblduYnaL9ELAAAAAElFTkSuQmCC',
	'base64'
);

/**
 * The heights the cover column takes over a few seconds, each change once, and whether the grey
 * loading placeholder was ever drawn in it.
 */
async function watchCover(page: Page): Promise<{ seen: number[]; placeholder: boolean }> {
	const seen: number[] = [];
	let placeholder = false;
	const start = Date.now();
	while (Date.now() - start < 3500) {
		const height = await page
			.evaluate(() => {
				const el = document.querySelector('[data-testid="item-cover"]');
				return el ? Math.round(el.getBoundingClientRect().height) : 0;
			})
			.catch(() => 0);
		// A column with nothing in it yet is not a cover; only a drawn one is measured.
		if (height > 50 && seen[seen.length - 1] !== height) seen.push(height);
		placeholder ||= await page
			.locator('[data-testid="item-cover"] [data-testid="cover-loading"]')
			.count()
			.then((n) => n > 0)
			.catch(() => false);
		await page.waitForTimeout(30);
	}
	return { seen, placeholder };
}

test('opening an item from its card does not change the height of its cover', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const item = await makeItem(request, uniqueName('Cover holds still'), type.slug);
	const up = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: { name: 'a.png', mimeType: 'image/png', buffer: RED },
			target_type: 'node',
			target_id: item.id,
			attribute_key: 'cover'
		}
	});
	expect(up.ok(), await up.text()).toBe(true);
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto('/items');
	await page.getByRole('button', { name: /grid/i }).first().click();
	await expect(page.locator('img[src$="/thumbnail"]')).toHaveCount(1);
	await expect(page.locator('img[src$="/thumbnail"]')).toHaveCSS('opacity', '1');
	// The page's own picture is slow, so every stage of loading is on screen for a while.
	await page.route(/\/api\/v1\/nodes\/[^/]+\/media$/, async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 1200));
		await route.continue();
	});
	await page.route(/\/api\/v1\/media\/[^/]+\/(content|thumbnail\?size=\d+)$/, async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 800));
		await route.continue();
	});

	await page.getByRole('link', { name: item.name }).first().click();
	const { seen, placeholder } = await watchCover(page);

	// The card's thumbnail stays up while the page loads, and the full picture fades in over it.
	expect(placeholder).toBe(false);
	expect(seen.length).toBeGreaterThan(0);
	// The cover is two by three, so about 480 tall in a 320 wide column; none of the stages
	// guessed a different shape and none of them changed it afterwards.
	const [first, ...rest] = seen;
	for (const height of rest) expect(Math.abs(height - first)).toBeLessThanOrEqual(3);
});
