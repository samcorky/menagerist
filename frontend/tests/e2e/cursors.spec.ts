import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The hand on everything that can be pressed and the arrow on what is disabled, from one rule
 * (#1788): a card, a chip, a menu row and a button alike.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const cursor = (el: Element) => getComputedStyle(el).cursor;

test('cards, chips, buttons and menu rows show the hand; disabled ones the arrow', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Poster'));
	await makeItem(request, 'Cursor test', type.slug);
	// The type chips show once there is more than one type to choose from.
	const other = await makeItemType(request, uniqueName('Book'));
	await makeItem(request, 'Cursor test too', other.slug);
	await page.goto('/items');

	const chip = page.getByRole('button', { name: type.label, exact: true });
	await expect(chip).toHaveAttribute('aria-pressed', 'false');
	expect(await chip.evaluate(cursor)).toBe('pointer');
	await chip.click();
	await expect(chip).toHaveAttribute('aria-pressed', 'true');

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
