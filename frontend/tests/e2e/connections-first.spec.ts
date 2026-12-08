import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * An item type can show its connections before its fields (#1079), for items the connections say
 * most about. The name and description stay first; the fields move to a Details card after the
 * connections. A subtype follows its parent unless it chooses for itself.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

// A subtype may not redeclare its parent's field, so it holds only its own choice.
const SCHEMA = (first?: boolean, withField = true) => ({
	$schema: 'https://json-schema.org/draft/2020-12/schema',
	type: 'object',
	properties: withField ? { signed_by: { type: 'string', title: 'Signed by' } } : {},
	'x-menagerist': {
		version: 1,
		...(withField ? { layout: [{ key: 'signed_by' }] } : {})
	}
});

const SETTINGS = (first?: boolean) => (first === undefined ? {} : { connections_first: first });

async function itemOfType(
	request: import('@playwright/test').APIRequestContext,
	first?: boolean,
	parent?: string
) {
	const type = await makeItemType(request, uniqueName('Signature'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: SCHEMA(first, !parent),
			settings: SETTINGS(first),
			...(parent ? { parent } : {})
		}
	});
	expect(patched.ok(), await patched.text()).toBe(true);
	const item = await makeItem(request, uniqueName('Signed print'), type.slug);
	const set = await request.patch(`/api/v1/nodes/${item.id}`, {
		data: { attributes: { signed_by: 'Jane Doe' } }
	});
	expect(set.ok(), await set.text()).toBe(true);
	return { type, item };
}

/** Whether the fields ("Signed by") come before the Connected to card on the page. */
async function fieldsBeforeConnections(page: Page): Promise<boolean> {
	return page.evaluate(() => {
		const all = [...document.querySelectorAll('main *')];
		const text = (needle: string) =>
			all.findIndex((el) => el.children.length === 0 && el.textContent?.trim() === needle);
		return text('Signed by') < text('Connected to');
	});
}

test('by default the fields come before the connections', async ({ page, request }) => {
	const { item } = await itemOfType(request);
	await page.goto(`/items/${item.id}`);
	await expect(page.getByText('Jane Doe')).toBeVisible();
	await expect(page.getByText('Connected to', { exact: true })).toBeVisible();

	expect(await fieldsBeforeConnections(page)).toBe(true);
	await expect(page.getByTestId('item-fields-card')).toHaveCount(0);
});

test('a type that puts connections first shows the fields in a Details card after them', async ({
	page,
	request
}) => {
	const { item } = await itemOfType(request, true);
	await page.goto(`/items/${item.id}`);
	await expect(page.getByText('Jane Doe')).toBeVisible();

	expect(await fieldsBeforeConnections(page)).toBe(false);
	await expect(page.getByTestId('item-fields-card')).toContainText('Signed by');
	// The name and description stay at the top.
	await expect(page.getByText(item.name, { exact: true }).first()).toBeVisible();

	// Editing is unchanged: the fields are edited with the name, where they always were.
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(page.getByLabel('Signed by')).toBeVisible();
	await expect(page.getByTestId('item-fields-card')).toHaveCount(0);
});

test('a subtype follows its parent, and can choose otherwise for itself', async ({
	page,
	request
}) => {
	const parent = await itemOfType(request, true);
	const follows = await itemOfType(request, undefined, parent.type.slug);
	const opts = await itemOfType(request, false, parent.type.slug);

	await page.goto(`/items/${follows.item.id}`);
	await expect(page.getByText('Jane Doe')).toBeVisible();
	await expect(page.getByTestId('item-fields-card')).toBeVisible();

	await page.goto(`/items/${opts.item.id}`);
	await expect(page.getByText('Jane Doe')).toBeVisible();
	await expect(page.getByTestId('item-fields-card')).toHaveCount(0);
});

test('the type editor sets it, and an untouched editor does not ask to discard', async ({
	page,
	request
}) => {
	const { type } = await itemOfType(request);
	await page.goto('/library/item-types');
	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	const box = dialog.getByRole('checkbox', { name: /Show connections before the fields/ });
	await expect(box).not.toBeChecked();
	await box.click();
	await expect(box).toBeChecked();
	await dialog.getByRole('button', { name: /^Save/ }).click();
	await expect(dialog).toBeHidden();

	const saved = (await (await request.get(`/api/v1/node-types/${type.id}`)).json()) as {
		settings: { connections_first: boolean | null };
		effective_settings: { connections_first: boolean };
	};
	expect(saved.settings.connections_first).toBe(true);
	expect(saved.effective_settings.connections_first).toBe(true);
});
