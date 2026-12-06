import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A name with no spaces in it wraps inside its space on a phone, clear of the header icons (#1187). */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('a long unbroken name stays clear of the header icons and inside the screen', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Thing'));
	const item = await makeItem(request, `SERIAL${'0123456789'.repeat(8)}`, type.slug);
	// Opened at desktop width and resized, as the page lays out for the width it starts at.
	await page.goto(`/items/${item.id}`);
	await expect(page.locator('[data-slot="card-title"]').first()).toContainText('SERIAL');
	if (process.env.SHOTS_DIR)
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/name-desktop.png` });
	await page.setViewportSize({ width: 360, height: 740 });
	await page.waitForTimeout(800);

	const title = page.locator('[data-slot="card-title"]').first();
	await expect(title).toContainText('SERIAL');
	const name = (await title.boundingBox())!;
	const share = (await page.getByRole('button', { name: 'Share' }).boundingBox())!;
	expect(name.x + name.width).toBeLessThanOrEqual(share.x);
	const overflow = await page.evaluate(
		() => document.documentElement.scrollWidth - document.documentElement.clientWidth
	);
	expect(overflow).toBeLessThanOrEqual(0);
	if (process.env.SHOTS_DIR)
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/name-phone.png` });
});
