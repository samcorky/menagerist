import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The hand on everything that can be pressed and the arrow on what is disabled, from one rule
 * (#1788): a card, a chip, a menu row and a button alike.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const cursor = (el: Element) => getComputedStyle(el).cursor;

async function shot(page: Page, name: string) {
	if (!process.env.SHOTS_DIR) return;
	const where = process.env.SHOTS_PHONE ? 'phone' : 'desktop';
	await page.screenshot({ path: `${process.env.SHOTS_DIR}/${name}-${where}.png` });
}

test('cards, chips, buttons and menu rows show the hand; disabled ones the arrow', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Poster'));
	await makeItem(request, 'Cursor test', type.slug);
	// The type chips show once there is more than one type to choose from.
	const other = await makeItemType(request, uniqueName('Book'));
	await makeItem(request, 'Cursor test too', other.slug);
	if (process.env.SHOTS_PHONE) await page.setViewportSize({ width: 360, height: 740 });
	await page.goto('/items');

	if (!process.env.SHOTS_PHONE) {
		// Its tooltip is off while the sidebar is open, which marks it disabled: still a link.
		const nav = page.getByRole('navigation').getByRole('link', { name: 'Collections' });
		expect(await nav.evaluate(cursor)).toBe('pointer');
	}
	const chip = page.getByRole('button', { name: type.label, exact: true });
	await expect(chip).toHaveAttribute('aria-pressed', 'false');
	expect(await chip.evaluate(cursor)).toBe('pointer');
	await chip.click();
	await expect(chip).toHaveAttribute('aria-pressed', 'true');
	// The chips are buttons now, so the keyboard reaches them.
	await chip.focus();
	await page.keyboard.press('Shift+Tab');
	await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
	await shot(page, 'type-chips');
	if (process.env.SHOTS_PHONE) return;

	await page.getByRole('button', { name: 'Select', exact: true }).click();
	const card = page.locator('[data-selectable-card]').first();
	expect(await card.evaluate(cursor)).toBe('pointer');
	// Nothing chosen yet, so the bar's actions cannot be pressed.
	const remove = page.getByRole('button', { name: 'Delete', exact: true });
	await expect(remove).toBeDisabled();
	expect(await remove.evaluate(cursor)).toBe('default');

	await page.keyboard.press('Escape');
	await page.getByRole('button', { name: /^Account menu for/ }).click();
	const row = page.getByRole('menuitem').first();
	await expect(row).toBeVisible();
	expect(await row.evaluate(cursor)).toBe('pointer');
});
