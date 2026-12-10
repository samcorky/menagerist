import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A connection type's slug can be changed, and what names the type by it changes with it. */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('renaming a slug takes the connections with it', async ({ page, request }) => {
	const label = uniqueName('Wrote');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', { data: { slug, label } });
	expect(made.ok(), await made.text()).toBe(true);
	const type = await made.json();
	const from = await makeItem(request, uniqueName('Author'));
	const to = await makeItem(request, uniqueName('Book'));
	const joined = await request.post('/api/v1/edges', {
		data: { source_id: from.id, target_id: to.id, type: slug }
	});
	expect(joined.ok(), await joined.text()).toBe(true);
	const edge = await joined.json();

	await page.goto('/library/connection-types');
	const row = page.getByRole('listitem').filter({ hasText: label });
	await row.getByRole('button', { name: 'Edit relationship type' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit relationship type' });
	await dialog.getByLabel('Slug').fill(`Penned by ${slug}`);
	await expect(dialog.getByText(`Saved as penned-by-${slug}`)).toBeVisible();
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(dialog).toBeHidden();

	await expect(row.getByText(`penned-by-${slug}`, { exact: true })).toBeVisible();
	const moved = await (await request.get(`/api/v1/edges/${edge.id}`)).json();
	expect(moved.type).toBe(`penned-by-${slug}`);

	await request.delete(`/api/v1/edges/${edge.id}`);
	await request.delete(`/api/v1/edge-types/${type.id}`);
});
