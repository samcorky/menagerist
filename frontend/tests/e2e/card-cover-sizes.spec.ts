import { test, expect } from './fixtures';
import { ownedData } from './helpers';
import { itemWithPhoto as withPhoto, watchThumbnails } from './photo-helpers';

/** A card's cover is offered in several sizes too, and each screen fetches the one that suits. */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const itemWithPhoto = (request: Parameters<typeof withPhoto>[0], name: string) =>
	withPhoto(request, makeItem, name);

test('the list response carries the cover sizes of a big photo', async ({ request }) => {
	const { item } = await itemWithPhoto(request, 'Card sizes API');
	const res = await request.get(`/api/v1/nodes?q=${encodeURIComponent('Card sizes API')}`);
	const items = (await res.json()) as {
		id: string;
		cover_thumbnail_url: string | null;
		cover_thumbnail_sizes: { width: number; url: string }[];
	}[];
	const found = items.find((i) => i.id === item.id);
	expect(found?.cover_thumbnail_url).toMatch(/\/thumbnail$/);
	expect(found?.cover_thumbnail_sizes.map((s) => s.width)).toEqual([640, 1280]);
});

async function openGrid(page: import('./fixtures').Page, name: string) {
	await page.goto('/items');
	await page.getByRole('button', { name: /grid/i }).first().click();
	const tile = page.getByRole('link', { name: new RegExp(name) }).first();
	await expect(tile).toBeVisible();
	// Covers load lazily, and other specs' items can put this one below the fold.
	await tile.scrollIntoViewIfNeeded();
	await page.waitForLoadState('networkidle');
}

test.describe('on a phone', () => {
	test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });

	test('a grid tile keeps the small thumbnail', async ({ page, request }) => {
		await itemWithPhoto(request, 'Card phone');
		const sizes = watchThumbnails(page);
		await openGrid(page, 'Card phone');
		await expect.poll(() => sizes.includes('small')).toBe(true);
		expect(sizes).not.toContain('640');
		expect(sizes).not.toContain('1280');
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/card-cover-sizes-phone.png` });
	});
});

test.describe('on a sharp screen', () => {
	test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });

	test('a grid tile takes the medium size, not the large one', async ({ page, request }) => {
		await itemWithPhoto(request, 'Card sharp');
		const sizes = watchThumbnails(page);
		await openGrid(page, 'Card sharp');
		await expect.poll(() => sizes.includes('640')).toBe(true);
		expect(sizes).not.toContain('1280');
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/card-cover-sizes-desktop.png` });
	});
});
