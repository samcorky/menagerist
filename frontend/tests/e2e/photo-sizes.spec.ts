import { test, expect } from './fixtures';
import { ownedData } from './helpers';
import { itemWithPhoto as withPhoto, watchThumbnails } from './photo-helpers';

/** A photo is offered in several sizes, and each screen fetches the one that suits it. */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const itemWithPhoto = (request: Parameters<typeof withPhoto>[0], name: string) =>
	withPhoto(request, makeItem, name);

test('the media list offers the larger sizes of a big photo, and each one is served', async ({
	request
}) => {
	const { assetId } = await itemWithPhoto(request, 'Sizes API check');

	const asset = (await (await request.get(`/api/v1/media/${assetId}`)).json()) as {
		thumbnail_width: number;
		thumbnail_sizes: { width: number; height: number; url: string }[];
	};
	expect(asset.thumbnail_sizes.map((s) => s.width)).toEqual([640, 1280]);
	for (const size of asset.thumbnail_sizes) {
		const served = await request.get(size.url);
		expect(served.status()).toBe(200);
		expect(served.headers()['content-type']).toBe('image/webp');
	}
	expect((await request.get(`/api/v1/media/${assetId}/thumbnail?size=999`)).status()).toBe(404);
});

test.describe('on a phone', () => {
	test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });

	test('the cover takes the medium size, not the large one', async ({ page, request }) => {
		const { item } = await itemWithPhoto(request, 'Sizes phone');
		const sizes = watchThumbnails(page);
		await page.goto(`/items/${item.id}`);
		await expect(page.getByText('Sizes phone').first()).toBeVisible();
		await expect.poll(() => sizes.filter((s) => s !== 'small').length).toBeGreaterThan(0);
		await page.waitForLoadState('networkidle');
		expect(sizes).toContain('640');
		expect(sizes).not.toContain('1280');
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/photo-sizes-phone.png` });
	});
});

test.describe('on a large sharp screen', () => {
	test.use({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });

	test('the cover takes the large size', async ({ page, request }) => {
		const { item } = await itemWithPhoto(request, 'Sizes sharp');
		const sizes = watchThumbnails(page);
		await page.goto(`/items/${item.id}`);
		await expect(page.getByText('Sizes sharp').first()).toBeVisible();
		await expect.poll(() => sizes.includes('1280')).toBe(true);
		await page.waitForLoadState('networkidle');
		expect(sizes).not.toContain('640');
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/photo-sizes-desktop.png` });
	});
});
