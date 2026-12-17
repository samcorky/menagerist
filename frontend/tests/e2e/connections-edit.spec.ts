import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A connection can be edited and removed from the Connections list, as from an item (#1453). */
const { makeItem, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];
test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

test('edits a connection’s details and removes it with an undo', async ({ page, request }) => {
	const label = uniqueName('Sold to');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			directional: true,
			attributes_schema: {
				$schema: 'https://json-schema.org/draft/2020-12/schema',
				type: 'object',
				properties: {
					note: { title: 'Note', type: 'string', 'x-menagerist': { kind: 'text' } }
				}
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	edgeTypeIds.push(edgeType.id);
	const poster = await makeItem(request, uniqueName('Poster'));
	const shop = await makeItem(request, uniqueName('Corner shop'));
	const made = await request.post('/api/v1/edges', {
		data: { source_id: poster.id, target_id: shop.id, type: edgeType.slug }
	});
	expect(made.status(), await made.text()).toBe(201);
	const edgeId = ((await made.json()) as { id: string }).id;

	await page.goto(`/library/connections?type=${edgeType.slug}`);
	const row = page.getByRole('row').filter({ hasText: poster.name });
	await expect(row).toHaveCount(1);
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/connections-edit-desktop.png` });
		await page.setViewportSize({ width: 390, height: 780 });
		await page.screenshot({ path: `${shots}/connections-edit-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await row.getByRole('button', { name: 'Edit connection' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit connection' });
	await dialog.getByLabel('Note').fill('Signed copy');
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(dialog).toBeHidden();
	// It is kept.
	const saved = await (await request.get(`/api/v1/edges/${edgeId}`)).json();
	expect(saved.attributes.note).toBe('Signed copy');

	await row.getByRole('button', { name: 'Remove connection' }).click();
	await expect(row).toHaveCount(0);
	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByRole('row').filter({ hasText: poster.name })).toHaveCount(1);
});

test('picks several connections, removes them together and undoes it', async ({
	page,
	request
}) => {
	const label = uniqueName('Bought from');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			directional: true
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	edgeTypeIds.push(edgeType.id);
	const shop = await makeItem(request, uniqueName('Shop'));
	const books = [
		await makeItem(request, uniqueName('Book')),
		await makeItem(request, uniqueName('Book'))
	];
	for (const book of books) {
		const made = await request.post('/api/v1/edges', {
			data: { source_id: book.id, target_id: shop.id, type: edgeType.slug }
		});
		expect(made.status(), await made.text()).toBe(201);
	}

	await page.goto(`/library/connections?type=${edgeType.slug}`);
	await expect(page.getByRole('row').filter({ hasText: shop.name })).toHaveCount(2);
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('checkbox', { name: 'Select all' }).click();
	await expect(page.getByTestId('selection-count')).toContainText('2');
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/connections-bulk-desktop.png` });
	await page.getByRole('toolbar').getByRole('button', { name: 'Remove' }).click();
	await expect(page.getByRole('row').filter({ hasText: shop.name })).toHaveCount(0);
	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByRole('row').filter({ hasText: shop.name })).toHaveCount(2);
	if (shots) {
		await page.setViewportSize({ width: 390, height: 780 });
		await page.getByRole('checkbox', { name: 'Select this connection' }).first().click();
		await page.screenshot({ path: `${shots}/connections-bulk-phone.png` });
	}
});
