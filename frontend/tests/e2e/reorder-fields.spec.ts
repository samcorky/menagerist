import type { APIRequestContext, Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { chooseItemType, ownedData, uniqueName } from './helpers';

const { makeItem, cleanUp } = ownedData();
const typeIds: string[] = [];
test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const id of typeIds.splice(0)) await request.delete(`/api/v1/node-types/${id}`);
});

const SHOTS = process.env.SHOTS_DIR;

/** The page on desktop and on a phone, for a pull request. */
async function shoot(page: Page, name: string) {
	if (!SHOTS) return;
	await page.waitForTimeout(1000);
	await page.screenshot({ path: `${SHOTS}/${name}-desktop.png` });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(500);
	await page.screenshot({ path: `${SHOTS}/${name}-phone.png` });
	await page.setViewportSize({ width: 1280, height: 720 });
}

const text = (title: string) => ({ type: 'string', title });

/** A type with Colour and Size, then a Buying section with Price and Shop. */
async function makeType(request: APIRequestContext) {
	const label = uniqueName('Reordered');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/node-types', {
		data: {
			slug,
			label,
			attributes_schema: {
				type: 'object',
				properties: {
					colour: text('Colour'),
					size: text('Size'),
					price: text('Price'),
					shop: text('Shop')
				},
				'x-menagerist': {
					layout: [
						{ key: 'colour' },
						{ key: 'size' },
						{ id: 'buying', section: 'Buying', items: [{ key: 'price' }, { key: 'shop' }] }
					]
				}
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const type = (await made.json()) as { id: string; slug: string };
	typeIds.push(type.id);
	return { label, ...type };
}

/** The given words in the order they appear in `where`. */
async function orderIn(where: Locator, words: string[]) {
	const all = await where.innerText();
	return [...words].sort((a, b) => all.indexOf(a) - all.indexOf(b));
}

test('reorder fields: move fields and a section up and down, kept everywhere', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	const item = await makeItem(request, uniqueName('Jumper'), type.slug);
	const filled = await request.patch(`/api/v1/nodes/${item.id}`, {
		data: { attributes: { colour: 'red', size: 'L', price: '5', shop: 'Market' } }
	});
	expect(filled.ok(), await filled.text()).toBeTruthy();

	await page.goto('/library/item-types');
	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Save', exact: true }) });
	const labels = form.getByLabel('Field label');
	await expect(labels).toHaveCount(4);

	// The first field cannot go up; Size goes above Colour.
	const menus = form.getByRole('button', { name: 'More field actions' });
	await menus.nth(0).click();
	await expect(page.getByRole('menuitem', { name: 'Move up' })).toBeDisabled();
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toBeHidden();
	await menus.nth(1).click();
	await page.getByRole('menuitem', { name: 'Move up' }).click();
	await expect(page.getByRole('menu')).toBeHidden();
	await expect(page.getByRole('status').filter({ hasText: 'moved' })).toHaveText(
		'Size moved to place 1 of 3'
	);
	await expect(menus.nth(0)).toBeFocused();

	// The whole section goes to the top, and Shop above Price within it.
	await form.getByRole('button', { name: 'More section actions' }).click();
	await page.getByRole('menuitem', { name: 'Move up' }).click();
	await expect(page.getByRole('menu')).toBeHidden();
	await form.getByRole('button', { name: 'More section actions' }).click();
	await page.getByRole('menuitem', { name: 'Move up' }).click();
	await expect(page.getByRole('menu')).toBeHidden();
	await expect(page.getByRole('status').filter({ hasText: 'moved' })).toHaveText(
		'Buying moved to place 1 of 3'
	);
	await menus.nth(1).click();
	await expect(page.getByRole('menuitem', { name: 'Move down' })).toBeDisabled();
	await page.getByRole('menuitem', { name: 'Move up' }).click();
	await expect(page.getByRole('menu')).toBeHidden();
	const order = ['Shop', 'Price', 'Size', 'Colour'];
	for (const [n, name] of order.entries()) await expect(labels.nth(n)).toHaveValue(name);
	await menus.nth(2).click();
	await shoot(page, 'reorder');
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toBeHidden();

	await form.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Item type updated')).toBeVisible();

	await page.goto(`/items/${item.id}`);
	await expect(page.getByText('Market')).toBeVisible();
	expect(await orderIn(page.locator('main'), order)).toEqual(order);

	await page.goto('/items/new');
	await chooseItemType(page, type.label);
	await expect(page.getByLabel('Shop')).toBeVisible();
	expect(await orderIn(page.locator('main form'), order)).toEqual(order);
});

test('reorder fields: move a field into a section and out of one', async ({ page, request }) => {
	const type = await makeType(request);
	await page.goto('/library/item-types');
	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Save', exact: true }) });
	const labels = form.getByLabel('Field label');
	const menus = form.getByRole('button', { name: 'More field actions' });
	const said = page.getByRole('status').filter({ hasText: 'moved' });
	await expect(labels).toHaveCount(4);

	// Colour into Buying, at its end.
	await menus.nth(0).click();
	await page.getByRole('menuitem', { name: 'Move to Buying' }).click();
	await expect(said).toHaveText('Colour moved to Buying');
	await expect(menus.nth(3)).toBeFocused();
	await expect(page.getByRole('menuitem', { name: 'Move out of section' })).toBeHidden();

	// Price out of Buying, just below it.
	await menus.nth(1).click();
	await page.getByRole('menuitem', { name: 'Move out of section' }).click();
	await expect(said).toHaveText('Price moved out of Buying');
	await expect(menus.nth(3)).toBeFocused();
	const order = ['Size', 'Shop', 'Colour', 'Price'];
	for (const [n, name] of order.entries()) await expect(labels.nth(n)).toHaveValue(name);
	await expect(page.getByRole('menu')).toHaveCount(0);
	// Shop is in the only section, so has nowhere else to go.
	await menus.nth(1).click();
	await expect(page.getByRole('menuitem', { name: 'Move out of section' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: /^Move to / })).toHaveCount(0);
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toHaveCount(0);
	await menus.nth(0).click();
	await expect(page.getByRole('menuitem', { name: 'Move to Buying' })).toBeVisible();
	if (SHOTS) await page.waitForTimeout(500);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/reorder-section-desktop.png` });
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toHaveCount(0);

	// On a phone the sections are where they can be reached.
	await page.setViewportSize({ width: 390, height: 844 });
	await menus.nth(0).click();
	await expect(page.getByRole('menuitem', { name: 'Move to Buying' })).toBeInViewport({ ratio: 1 });
	if (SHOTS) await page.waitForTimeout(500);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/reorder-section-phone.png` });
	await page.keyboard.press('Escape');
	await expect(page.getByRole('menu')).toHaveCount(0);
	await page.setViewportSize({ width: 1280, height: 720 });

	await form.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Item type updated')).toBeVisible();
	const saved = await request.get(`/api/v1/node-types/${type.id}`);
	const layout = ((await saved.json()) as { attributes_schema: Record<string, unknown> })
		.attributes_schema['x-menagerist'] as { layout: unknown };
	expect(layout.layout).toEqual([
		{ key: 'size' },
		{ id: 'buying', section: 'Buying', items: [{ key: 'shop' }, { key: 'colour' }] },
		{ key: 'price' }
	]);
});
