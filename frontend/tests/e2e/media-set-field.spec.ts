import { expect, test } from './fixtures';
import { createItemType, uniqueName } from './helpers';

/** A media set is a field of an item type that holds files, not a value (#1206). */
test('a media set is added to an item type as a field that holds no value', async ({
	page,
	request
}) => {
	const label = uniqueName('Boxed');
	await createItemType(page, {
		label,
		fields: [
			{ label: 'Name' },
			{ label: 'Photos of the box', kind: 'media' },
			{ label: 'Receipt scans', kind: 'media' }
		]
	});

	const found = await request.get('/api/v1/node-types', { params: { q: label } });
	const [type] = (await found.json()) as {
		id: string;
		slug: string;
		attributes_schema: { properties: Record<string, Record<string, unknown>> };
	}[];
	const sets = Object.values(type.attributes_schema.properties).filter(
		(prop) => (prop['x-menagerist'] as { kind?: string } | undefined)?.kind === 'media'
	);
	// The stored object has no order of its own: the type's layout holds it.
	expect(sets.map((prop) => [prop.title, prop.type]).sort()).toEqual([
		['Photos of the box', 'null'],
		['Receipt scans', 'null']
	]);

	// The item form has no row for it: the files are not a value to type in.
	const made = await request.post('/api/v1/nodes', {
		data: { name: 'Boxed set', type: type.slug }
	});
	expect(made.status(), await made.text()).toBe(201);
	const item = (await made.json()) as { id: string };
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Edit', exact: true }).first().click();
	await expect(page.getByLabel('Name', { exact: true }).first()).toBeVisible();
	await expect(page.getByText('Files are added under')).toHaveCount(0);

	await request.delete(`/api/v1/nodes/${item.id}`);
	await request.delete(`/api/v1/node-types/${type.id}`);
});

test('a media set takes any file or pictures only, and can be kept from the cover', async ({
	page,
	request
}) => {
	const label = uniqueName('Settings');
	await createItemType(page, { label, fields: [{ label: 'Receipts', kind: 'media' }] });
	await page
		.getByRole('listitem')
		.filter({ hasText: label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	await dialog.getByLabel('Takes').selectOption({ label: 'Pictures only' });
	await dialog.getByLabel('Cover').selectOption({ label: 'Never the cover' });
	await dialog.getByLabel('Holds').selectOption({ label: 'Up to 3' });
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Item type updated')).toBeVisible();

	const found = await request.get('/api/v1/node-types', { params: { q: label } });
	const [type] = (await found.json()) as {
		id: string;
		attributes_schema: { properties: Record<string, Record<string, unknown>> };
	}[];
	const [prop] = Object.values(type.attributes_schema.properties);
	expect(prop['x-menagerist']).toMatchObject({
		kind: 'media',
		display: 'images',
		cover: 'no',
		max: '3'
	});

	await request.delete(`/api/v1/node-types/${type.id}`);
});
