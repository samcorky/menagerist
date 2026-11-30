import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The "Enrich from" section of the item type editor: it is there when a type is created as well
 * as when one is edited, and having it does not make an untouched editor look changed.
 */
const { makeItemType, cleanUp } = ownedData();
const ENABLED = 'enrichment_open_library.enabled';

test.beforeEach(async ({ request }) => {
	const on = await request.patch('/api/v1/settings/instance', {
		data: { values: { [ENABLED]: true } }
	});
	expect(on.ok(), await on.text()).toBe(true);
});

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	await request.delete(`/api/v1/settings/instance/${ENABLED}`);
});

test('a source can be chosen while a new item type is created', async ({ page, request }) => {
	const label = uniqueName('Book');
	await page.goto('/library/item-types');

	await page.getByRole('button', { name: 'New item type' }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByLabel('Name', { exact: true }).fill(label);
	await expect(dialog.getByTestId('enrich-from')).toBeVisible();
	await dialog.getByLabel('Enrich from').selectOption({ label: 'Open Library' });
	await expect(dialog.getByRole('button', { name: 'Remove Open Library' })).toBeVisible();
	await dialog.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();

	const types = await request.get('/api/v1/node-types', { params: { q: label } });
	const [created] = (await types.json()) as { id: string }[];
	const sources = await request.get(`/api/v1/enrichment/types/${created.id}/sources`);
	expect(((await sources.json()) as { provider: string }[]).map((s) => s.provider)).toEqual([
		'open_library'
	]);
	await request.delete(`/api/v1/node-types/${created.id}`);
});

test('closing an untouched editor of a type with a source does not ask to discard', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const set = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: { sources: [{ provider: 'open_library', kind: 'book' }] }
	});
	expect(set.ok(), await set.text()).toBe(true);
	await page.goto('/library/item-types');

	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByRole('button', { name: 'Remove Open Library' })).toBeVisible();
	await dialog.getByRole('button', { name: 'Cancel' }).click();

	await expect(dialog).toBeHidden();
	await expect(page.getByRole('group', { name: 'Discard changes?' })).toHaveCount(0);
});
