import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** The full-screen viewer for an item's pictures (#1208). */
const { makeItem, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

async function attach(request: APIRequestContext, itemId: string, name: string, asset: string) {
	const res = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: { name, mimeType: 'image/jpeg', buffer: picture(asset) },
			target_type: 'node',
			target_id: itemId
		}
	});
	expect(res.status(), await res.text()).toBeLessThan(300);
}

async function threePictures(request: APIRequestContext) {
	const item = await makeItem(request, uniqueName('Pictures'));
	await attach(request, item.id, 'front.jpg', 'cover-landscape.jpg');
	await attach(request, item.id, 'back.jpg', 'cover-portrait.jpg');
	await attach(request, item.id, 'side.jpg', 'cover-rotated.jpg');
	return item;
}

async function openFirst(page: import('./fixtures').Page, itemId: string) {
	await page.goto(`/items/${itemId}`);
	const card = page.getByRole('button', { name: /^Open front\.jpg|front\.jpg$/ }).first();
	await card.waitFor();
	await card.click();
	const viewer = page.getByTestId('media-viewer');
	await expect(viewer).toBeVisible();
	return { viewer, card };
}

test('a picture opens in the viewer, and the arrow keys move between pictures', async ({
	page,
	request
}) => {
	const item = await threePictures(request);
	const { viewer } = await openFirst(page, item.id);

	const name = viewer.getByTestId('viewer-name');
	const position = viewer.getByTestId('viewer-position');
	await expect(position).toHaveText(/^\d of 3$/);
	const first = await name.textContent();

	await page.keyboard.press('ArrowRight');
	await expect(name).not.toHaveText(first ?? '');
	const second = await position.textContent();
	await page.keyboard.press('ArrowLeft');
	await expect(name).toHaveText(first ?? '');
	await viewer.getByRole('button', { name: 'Picture 3 of 3' }).click();
	await expect(position).toHaveText('3 of 3');
	expect(second).not.toBe('3 of 3');
	await expect(viewer.getByRole('button', { name: 'Next picture' })).toHaveCount(0);
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/viewer-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/viewer-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('+ and - zoom the picture, 0 fits it, and Escape closes the viewer', async ({
	page,
	request
}) => {
	const item = await threePictures(request);
	const { viewer } = await openFirst(page, item.id);

	await expect(viewer.getByTestId('viewer-zoom')).toHaveText('Fit');
	await page.keyboard.press('+');
	await expect(viewer.getByTestId('viewer-zoom')).toHaveText('150%');
	await page.keyboard.press('+');
	await expect(viewer.getByTestId('viewer-zoom')).toHaveText('200%');
	await page.keyboard.press('-');
	await expect(viewer.getByTestId('viewer-zoom')).toHaveText('150%');
	await page.keyboard.press('0');
	await expect(viewer.getByTestId('viewer-zoom')).toHaveText('Fit');

	await page.keyboard.press('Escape');
	await expect(viewer).toBeHidden();
});

test('closing the viewer returns focus to the card, and Back closes it first', async ({
	page,
	request
}) => {
	const item = await threePictures(request);
	const { viewer, card } = await openFirst(page, item.id);

	await page.getByRole('button', { name: 'Close viewer' }).click();
	await expect(viewer).toBeHidden();
	await expect(card).toBeFocused();

	await card.click();
	await expect(viewer).toBeVisible();
	await page.goBack();
	await expect(viewer).toBeHidden();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));
});

test('the cover is set from the viewer', async ({ page, request }) => {
	const item = await threePictures(request);
	const { viewer } = await openFirst(page, item.id);
	const name = (await viewer.getByTestId('viewer-name').textContent()) ?? '';

	await viewer.getByRole('button', { name: 'Set as cover' }).first().click();
	await expect(viewer.getByRole('button', { name: 'Remove as cover' }).first()).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(
		page.locator('[data-slot="attachment"]').filter({ hasText: name }).getByTestId('cover-badge')
	).toBeVisible();
});

test('a picture is deleted from the viewer, which then shows the next', async ({
	page,
	request
}) => {
	const item = await threePictures(request);
	const { viewer } = await openFirst(page, item.id);
	const name = (await viewer.getByTestId('viewer-name').textContent()) ?? '';

	await viewer.getByTestId('viewer-details').getByRole('button', { name: 'Delete' }).click();
	await page.getByRole('button', { name: 'Delete', exact: true }).last().click();

	await expect(viewer.getByTestId('viewer-position')).toHaveText(/of 2$/);
	await expect(viewer.getByTestId('viewer-name')).not.toHaveText(name);
});

test('the full-size picture replaces the thumbnail in the same place, without a jump', async ({
	page,
	request
}) => {
	const item = await threePictures(request);
	// Hold the full-size picture back so the thumbnail is what is on screen first.
	await page.route('**/api/v1/media/*/content', async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 1200));
		await route.continue();
	});
	const { viewer } = await openFirst(page, item.id);
	const thumb = viewer.getByTestId('viewer-thumb');
	const full = viewer.getByTestId('viewer-image');
	await expect(thumb).toBeVisible();
	// The viewer eases in as it opens; measure once that has finished, so only a swap can move it.
	await viewer.evaluate((el) =>
		Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished))
	);

	const before = await thumb.boundingBox();
	expect(before).not.toBeNull();
	await expect(full).toHaveCSS('opacity', '1', { timeout: 10_000 });
	const after = await full.boundingBox();
	const stillThumb = await thumb.boundingBox();

	// Both pictures fill the same box, so nothing moves when the full one fades in.
	for (const box of [after, stillThumb]) {
		expect(Math.abs((box?.x ?? -1) - (before?.x ?? 0))).toBeLessThan(1);
		expect(Math.abs((box?.y ?? -1) - (before?.y ?? 0))).toBeLessThan(1);
		expect(Math.abs((box?.width ?? -1) - (before?.width ?? 0))).toBeLessThan(1);
		expect(Math.abs((box?.height ?? -1) - (before?.height ?? 0))).toBeLessThan(1);
	}
});
