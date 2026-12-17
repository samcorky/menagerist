import { test, expect, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Smart collections of items that filter on what a connection's own fields hold (#1501): a text
 * part, a number and a place, kept, reopened and read back. Each test makes its own connection
 * type and items.
 */
const { makeItem, trackCollectionFromUrl, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

const link = (page: Page, name: string) => page.getByRole('link', { name: new RegExp(name) });

async function seed(request: Parameters<typeof makeItem>[0]) {
	const suffix = uniqueName('x').replace(/\W+/g, '');
	const label = `Stars ${suffix}`;
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug,
			label,
			directional: true,
			attributes_schema: {
				type: 'object',
				properties: {
					part: { title: 'Part', type: 'string', 'x-menagerist': { kind: 'text' } },
					years: { title: 'Years', type: 'number', 'x-menagerist': { kind: 'number' } },
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);

	const young = await makeItem(request, `Young${suffix}`);
	const old = await makeItem(request, `Old${suffix}`);
	const none = await makeItem(request, `None${suffix}`);
	const person = await makeItem(request, `Person${suffix}`);
	for (const [film, attributes] of [
		[young, { part: 'Young Chani', years: 3, spot: { lat: 50.2632, lon: -5.051 } }],
		[old, { part: 'Old Jessica', years: 1, spot: { lat: 51.5074, lon: -0.1278 } }]
	] as const) {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: film.id, target_id: person.id, type: slug, attributes }
		});
		expect(res.status(), await res.text()).toBe(201);
	}
	const bare = await makeItem(request, `Bare${suffix}`);
	const res = await request.post('/api/v1/edges', {
		data: { source_id: bare.id, target_id: person.id, type: slug, attributes: { part: 'Extra' } }
	});
	expect(res.status(), await res.text()).toBe(201);
	return { label, slug, young, old, none, bare, suffix };
}

async function openRow(page: Page, label: string) {
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Condition 1, field' }).click();
	await page.getByPlaceholder('Search fields…').fill('Connection');
	await page.getByRole('option', { name: 'Connection', exact: true }).click();
	await dialog.getByLabel('Condition 1, connection type').selectOption({ label });
	return dialog;
}

test('films whose connection has a part, a number and a place, saved as a smart collection', async ({
	page,
	request
}) => {
	const seeded = await seed(request);
	const name = uniqueName('Young stars');
	await page.goto(`/items?q=${seeded.suffix}`);
	const dialog = await openRow(page, seeded.label);

	await dialog
		.getByRole('button', { name: "Condition 1, filter the connection's details" })
		.click();
	const field = dialog.getByLabel('Condition 1, connection detail 1, field');
	await field.selectOption({ label: 'Part' });
	await dialog
		.getByLabel('Condition 1, connection detail 1, how to compare')
		.selectOption({ label: 'contains' });
	await dialog
		.getByRole('textbox', { name: 'Condition 1, connection detail 1, value', exact: true })
		.fill('young');
	await expect(link(page, seeded.young.name)).toBeVisible();
	await expect(link(page, seeded.old.name)).toHaveCount(0);
	await expect(link(page, seeded.none.name)).toHaveCount(0);

	// A number on the same connection: both have to hold together.
	await dialog
		.getByRole('button', { name: "Condition 1, filter the connection's details" })
		.click();
	await dialog
		.getByLabel('Condition 1, connection detail 2, field')
		.selectOption({ label: 'Years' });
	await dialog
		.getByLabel('Condition 1, connection detail 2, how to compare')
		.selectOption({ label: 'is at least' });
	await dialog
		.getByRole('spinbutton', { name: 'Condition 1, connection detail 2, value', exact: true })
		.fill('5');
	await expect(link(page, seeded.young.name)).toHaveCount(0);
	await dialog
		.getByRole('spinbutton', { name: 'Condition 1, connection detail 2, value', exact: true })
		.fill('2');
	await expect(link(page, seeded.young.name)).toBeVisible();
	await dialog.getByRole('button', { name: 'Done' }).click();

	await page.getByRole('button', { name: 'Save as smart collection' }).click();
	const save = page.getByRole('dialog', { name: 'Save as smart collection' });
	await save.getByLabel('Name').fill(name);
	await save.getByRole('button', { name: 'Save smart collection' }).click();
	await page.waitForURL(/\/collections\/(?!$)[^/]+$/);
	trackCollectionFromUrl(page);

	// The collection lists the same items, and says what it asks, details included.
	await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
	await expect(link(page, seeded.young.name)).toBeVisible();
	await expect(link(page, seeded.old.name)).toHaveCount(0);
	// Either end of the connection counts: the film and the person it names.
	await expect(page.getByText('2 items', { exact: true })).toBeVisible();
	await expect(page.getByText(/Part contains young/i).first()).toBeVisible();

	// It survives a reload, and a change to the connection moves the item out.
	await page.reload();
	await expect(link(page, seeded.young.name)).toBeVisible();
	const edges = await request.get('/api/v1/edges', { params: { node_id: seeded.young.id } });
	const [edge] = (await edges.json()) as { id: string; attributes: object }[];
	const patched = await request.patch(`/api/v1/edges/${edge.id}`, {
		data: { attributes: { part: 'Grown up Chani', years: 3 } }
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	await page.reload();
	await expect(link(page, seeded.young.name)).toHaveCount(0);
	await expect(page.getByText('No items match these conditions')).toBeVisible();
});

test('a connection with a place, or without one, finds the items', async ({ page, request }) => {
	const seeded = await seed(request);
	await page.goto(`/items?q=${seeded.suffix}`);
	const dialog = await openRow(page, seeded.label);
	await dialog
		.getByRole('button', { name: "Condition 1, filter the connection's details" })
		.click();
	await dialog
		.getByLabel('Condition 1, connection detail 1, field')
		.selectOption({ label: 'Spot' });
	await dialog
		.getByLabel('Condition 1, connection detail 1, how to compare')
		.selectOption({ label: 'is set' });
	await expect(link(page, seeded.young.name)).toBeVisible();
	await expect(link(page, seeded.old.name)).toBeVisible();
	await expect(link(page, seeded.bare.name)).toHaveCount(0);
	await dialog
		.getByLabel('Condition 1, connection detail 1, how to compare')
		.selectOption({ label: 'is not set' });
	await expect(link(page, seeded.bare.name)).toBeVisible();
	await expect(link(page, seeded.young.name)).toHaveCount(0);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/smart-details-desktop.png` });
		await page.setViewportSize({ width: 390, height: 780 });
		await page.waitForTimeout(600);
		await page.screenshot({ path: `${shots}/smart-details-phone.png` });
	}
});
