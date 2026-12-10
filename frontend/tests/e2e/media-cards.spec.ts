import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** The cards in an item's media: the Cover badge, select mode, and the Files section (#1209). */
const { makeItem, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

async function attach(
	request: APIRequestContext,
	itemId: string,
	file: { name: string; type: string; body: Buffer },
	cover = false
) {
	const res = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: { name: file.name, mimeType: file.type, buffer: file.body },
			target_type: 'node',
			target_id: itemId,
			...(cover ? { attribute_key: 'cover' } : {})
		}
	});
	expect(res.status(), await res.text()).toBeLessThan(300);
}

const jpeg = (name: string, asset: string) => ({
	name,
	type: 'image/jpeg',
	body: picture(asset)
});

async function withMedia(request: APIRequestContext) {
	const item = await makeItem(request, uniqueName('Cards'));
	await attach(request, item.id, jpeg('front.jpg', 'cover-landscape.jpg'), true);
	await attach(request, item.id, jpeg('back.jpg', 'cover-portrait.jpg'));
	await attach(request, item.id, jpeg('side.jpg', 'cover-rotated.jpg'));
	await attach(request, item.id, {
		name: 'receipt.txt',
		type: 'text/plain',
		body: Buffer.from('Receipt, 3 March')
	});
	return item;
}

test('the cover is marked with a badge on its card', async ({ page, request }) => {
	const item = await withMedia(request);
	await page.goto(`/items/${item.id}`);

	await expect(page.getByTestId('cover-badge')).toHaveCount(1);
	await expect(page.getByTestId('cover-badge')).toHaveText('Cover');
	if (process.env.SHOTS_DIR) {
		await page.getByTestId('files-toggle').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/cards-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.getByTestId('files-toggle').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/cards-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.getByRole('button', { name: 'More actions for back.jpg' }).click();
	await page.getByRole('menuitem', { name: 'Set as cover' }).click();
	await expect(
		page
			.locator('[data-slot="attachment"]')
			.filter({ hasText: 'back.jpg' })
			.getByTestId('cover-badge')
	).toBeVisible();
	await expect(page.getByTestId('cover-badge')).toHaveCount(1);
});

test('files are picked in select mode and deleted together', async ({ page, request }) => {
	const item = await withMedia(request);
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'View back.jpg' }).waitFor();

	await page.getByRole('button', { name: 'Select', exact: true }).click();
	// A click on a card ticks it, and does not open the viewer.
	await page.getByRole('button', { name: 'Select back.jpg' }).click();
	await page.getByRole('checkbox', { name: 'Select side.jpg' }).click();
	await expect(page.getByTestId('media-viewer')).toHaveCount(0);
	const bar = page.getByTestId('media-bulk-bar');
	await expect(bar).toContainText('2 selected');
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/cards-select-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await bar.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/cards-select-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await bar.getByRole('button', { name: 'Delete' }).click();
	const dialog = page.getByRole('alertdialog').or(page.getByRole('dialog'));
	await expect(dialog.getByText('Delete 2 files?')).toBeVisible();
	await dialog.getByRole('button', { name: 'Delete', exact: true }).click();

	await expect(page.getByText('Deleted 2 files')).toBeVisible();
	await expect(page.getByRole('button', { name: 'View back.jpg' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'View side.jpg' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'View front.jpg' })).toBeVisible();
	// Select mode ends once the files are gone.
	await expect(page.getByTestId('media-bulk-bar')).toHaveCount(0);
});

test('Cancel leaves select mode without changing anything', async ({ page, request }) => {
	const item = await withMedia(request);
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'View front.jpg' }).waitFor();

	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('button', { name: 'Select all' }).click();
	await expect(page.getByTestId('media-bulk-bar')).toContainText('4 selected');
	await page.getByRole('button', { name: 'Cancel' }).first().click();

	await expect(page.getByTestId('media-bulk-bar')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'View front.jpg' })).toBeVisible();
});

test('the Files section folds away, and stays folded after a reload', async ({ page, request }) => {
	const item = await withMedia(request);
	await page.goto(`/items/${item.id}`);
	const toggle = page.getByTestId('files-toggle');
	await expect(toggle).toContainText('Files (1)');
	await expect(page.getByText('receipt.txt')).toBeVisible();

	await toggle.click();
	await expect(page.getByText('receipt.txt')).toBeHidden();

	await page.reload();
	await expect(page.getByTestId('files-toggle')).toContainText('Files (1)');
	await expect(page.getByText('receipt.txt')).toBeHidden();

	// Put it back, so other specs on this browser start open.
	await page.getByTestId('files-toggle').click();
	await expect(page.getByText('receipt.txt')).toBeVisible();
});

test('cards stay wide enough to read where the window is wide but the section is not', async ({
	page,
	request
}) => {
	const item = await withMedia(request);
	await page.setViewportSize({ width: 700, height: 800 });
	await page.goto(`/items/${item.id}`);

	const card = page
		.getByTestId('cover-badge')
		.locator('xpath=ancestor::*[contains(@class,"rounded-2xl")][1]');
	for (const width of [360, 700, 1100]) {
		await page.setViewportSize({ width, height: 800 });
		await expect
			.poll(async () => (await card.boundingBox())?.width ?? 0)
			.toBeGreaterThanOrEqual(115);
	}
});
