import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Totals on a collection page: the automatic ones (money added up per currency, numbers
 * averaged), adding one, removing one and going back to automatic. The database is shared, so
 * each test creates its own type, items and collection and removes them afterwards.
 */
test.describe.configure({ mode: 'serial' });

const { makeCollection, makeItem, makeItemType, addToCollection, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

const SCHEMA = {
	type: 'object',
	properties: {
		price: { title: 'Price', type: 'object', 'x-menagerist': { kind: 'money' } },
		score: { title: 'Score', type: 'number' },
		note: { title: 'Note', type: 'string' }
	}
};

/** A collection of three priced items (two in pounds, one in dollars) of a type of its own. */
async function pricedCollection(request: APIRequestContext) {
	const type = await makeItemType(request, uniqueName('Gadget'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { attributes_schema: SCHEMA }
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const collection = await makeCollection(request, uniqueName('Totals'));
	const ids: string[] = [];
	for (const [price, currency, score] of [
		[10, 'GBP', 4],
		[5.5, 'GBP', 2],
		[3, 'USD', 3]
	] as const) {
		const item = await makeItem(request, uniqueName('Thing'), type.slug);
		const res = await request.patch(`/api/v1/nodes/${item.id}`, {
			data: { attributes: { price: { value: price, currency }, score } }
		});
		expect(res.ok(), await res.text()).toBeTruthy();
		ids.push(item.id);
	}
	await addToCollection(request, collection.id, ids);
	return { ...collection, typeSlug: type.slug };
}

test('shows automatic totals, one value per currency', async ({ page, request }) => {
	const collection = await pricedCollection(request);

	await page.goto(`/collections/${collection.id}`);

	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals.getByText('Total price', { exact: true })).toBeVisible();
	await expect(totals).toContainText('£15.50');
	await expect(totals).toContainText('US$3.00');
	await expect(totals.getByText('Average score', { exact: true })).toBeVisible();
	await expect(totals).toContainText('3');
	await page.screenshot({ path: test.info().outputPath('totals-automatic.png') });
	await page.setViewportSize({ width: 390, height: 800 });
	await expect(totals).toBeVisible();
	await page.screenshot({ path: test.info().outputPath('totals-mobile.png') });
});

test('adds a total, removes one, and goes back to automatic', async ({ page, request }) => {
	const collection = await pricedCollection(request);
	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals).toContainText('£15.50');

	await totals.getByRole('button', { name: 'Edit totals' }).click();
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	const field = dialog.getByLabel('Field');
	const score = await field.locator('option', { hasText: 'Score' }).getAttribute('value');
	await field.selectOption(score!);
	await dialog.getByLabel('Show the').selectOption('max');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();
	await expect(totals.getByText('Highest', { exact: false }).first()).toBeVisible();
	await expect(totals).toContainText('4');
	await page.screenshot({ path: test.info().outputPath('totals-added.png') });

	await totals.getByRole('button', { name: /^Remove Total price/ }).click();
	await expect(totals.getByText('Total price', { exact: true })).toHaveCount(0);

	await totals.getByRole('button', { name: 'Use automatic totals' }).click();
	await expect(totals.getByText('Total price', { exact: true })).toBeVisible();
	await expect(totals.getByRole('button', { name: 'Use automatic totals' })).toHaveCount(0);
});

test('keeps an empty choice: removing every total shows none', async ({ page, request }) => {
	const collection = await pricedCollection(request);
	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await totals.getByRole('button', { name: 'Edit totals' }).click();

	await totals.getByRole('button', { name: /^Remove Total price/ }).click();
	await totals.getByRole('button', { name: /^Remove Average score/ }).click();

	await expect(totals.getByText('Total price', { exact: true })).toHaveCount(0);
	await page.reload();
	await expect(
		page.getByRole('region', { name: 'Totals' }).getByText('Total price', { exact: true })
	).toHaveCount(0);
});

test('a total that no longer works is marked on its own and can be removed', async ({
	page,
	request
}) => {
	const collection = await pricedCollection(request);
	const saved = await request.patch(`/api/v1/collections/${collection.id}`, {
		data: {
			summary: [{ fn: 'sum', type: collection.typeSlug, key: 'note' }, { fn: 'count' }]
		}
	});
	expect(saved.ok(), await saved.text()).toBeTruthy();

	await page.goto(`/collections/${collection.id}`);

	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals.getByText("Can't be worked out")).toBeVisible();
	await expect(totals.getByText('Items', { exact: true })).toBeVisible();
	await expect(totals.getByText('3', { exact: true })).toBeVisible();
	await totals.getByRole('button', { name: 'Edit totals' }).click();
	await totals.getByRole('button', { name: /^Remove Total note/ }).click();
	await expect(totals.getByText("Can't be worked out")).toHaveCount(0);
});

test('removing a total leaves the others showing their own values', async ({ page, request }) => {
	const collection = await pricedCollection(request);
	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals).toContainText('£15.50');
	await totals.getByRole('button', { name: 'Edit totals' }).click();

	await totals.getByRole('button', { name: /^Remove Total price/ }).click();

	await expect(totals.getByText('Average score', { exact: true })).toBeVisible();
	await expect(totals).not.toContainText('£15.50');
	await expect(totals).toContainText('3');
});

/** A collection of three items, two tagged "rare" and one "plain". */
async function taggedCollection(request: APIRequestContext) {
	const collection = await makeCollection(request, uniqueName('Tagged'));
	const ids: string[] = [];
	for (const tag of ['rare', 'rare', 'plain']) {
		const item = await makeItem(request, uniqueName('Thing'));
		const res = await request.patch(`/api/v1/nodes/${item.id}`, { data: { tags: [tag] } });
		expect(res.ok(), await res.text()).toBeTruthy();
		ids.push(item.id);
	}
	await addToCollection(request, collection.id, ids);
	return collection;
}

test('shows a total split by tag, most items first', async ({ page, request }) => {
	const collection = await taggedCollection(request);
	const saved = await request.patch(`/api/v1/collections/${collection.id}`, {
		data: { summary: [{ fn: 'count', by: 'tag' }] }
	});
	expect(saved.ok(), await saved.text()).toBeTruthy();

	await page.goto(`/collections/${collection.id}`);

	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals.getByText('3', { exact: true }).first()).toBeVisible();
	const split = totals.getByRole('group', { name: 'Items by tag' });
	await expect(split.locator('dt')).toHaveText(['rare', 'plain']);
	await expect(split.locator('dd')).toHaveText(['2', '1']);
	await page.screenshot({ path: test.info().outputPath('totals-split-by-tag.png') });
});

test('adds a split total from the dialog and keeps it after a reload', async ({
	page,
	request
}) => {
	const collection = await pricedCollection(request);
	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals).toContainText('£15.50');

	await totals.getByRole('button', { name: 'Edit totals' }).click();
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	const field = dialog.getByLabel('Field');
	const score = await field.locator('option', { hasText: 'Score' }).getAttribute('value');
	await field.selectOption(score!);
	await dialog.getByLabel('Show the').selectOption('max');
	await dialog.getByLabel('Split by').selectOption('tag');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();

	// None of the items has a tag, so the whole figure is one group.
	const split = page.getByRole('region', { name: 'Totals' }).getByRole('group', {
		name: /^Highest score by tag$/i
	});
	await expect(split.locator('dt')).toHaveText(['No tag']);
	await page.reload();
	await expect(split.locator('dd')).toHaveText(['4']);
});

test('counts the items, split by tag, without choosing a field', async ({ page, request }) => {
	const collection = await pricedCollection(request);
	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals).toContainText('£15.50');

	await totals.getByRole('button', { name: 'Edit totals' }).click();
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	await dialog.getByLabel('Field').selectOption({ label: 'Number of items' });
	await expect(dialog.getByLabel('Show the')).toBeHidden();
	await dialog.getByLabel('Split by').selectOption('tag');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();

	// None of the three items has a tag, so they are one group.
	const split = totals.getByRole('group', { name: 'Items by tag' });
	await expect(split.locator('dt')).toHaveText(['No tag']);
	await expect(split.locator('dd')).toHaveText(['3']);
	await page.screenshot({ path: test.info().outputPath('totals-count-by-tag.png') });
});

test('a collection with nothing to total offers a quiet way to count its items by type', async ({
	page,
	request
}) => {
	// Untyped items: no field to total, so the strip used to be left out and there was no way in.
	const collection = await makeCollection(request, uniqueName('Plain'));
	const ids: string[] = [];
	for (let i = 0; i < 2; i++) ids.push((await makeItem(request, uniqueName('Loose'))).id);
	await addToCollection(request, collection.id, ids);
	await page.goto(`/collections/${collection.id}`);

	// Only a small button: no heading, no "No totals shown", no empty area.
	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals.getByRole('button', { name: 'Add a total' })).toBeVisible();
	await expect(totals.getByText('No totals shown.')).toHaveCount(0);

	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	// Only counts are offered, since no field can be totalled. Connections can be counted too
	// once any connection type exists, which other tests leave behind in a shared database.
	const options = dialog.getByLabel('Field').locator('option');
	await expect(options).not.toHaveCount(0);
	const labels = await options.allTextContents();
	expect(labels).toContain('Number of items');
	expect(labels.filter((label) => !label.startsWith('Number of'))).toEqual([]);
	await dialog.getByLabel('Field').selectOption({ label: 'Number of items' });
	await dialog.getByLabel('Split by').selectOption('type');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();

	const split = totals.getByRole('group', { name: 'Items by item type' });
	await expect(split.locator('dt')).toHaveText(['No item type']);
	await expect(split.locator('dd')).toHaveText(['2']);

	// It stays after a reload, and removing it leaves the quiet button again.
	await page.reload();
	await expect(totals.getByRole('group', { name: 'Items by item type' })).toBeVisible();
	await totals.getByRole('button', { name: 'Edit totals' }).click();
	await totals.getByRole('button', { name: /^Remove / }).click();
	await totals.getByRole('button', { name: 'Done' }).click();
	await expect(totals.getByRole('button', { name: 'Add a total' })).toBeVisible();
	await expect(totals.getByText('No totals shown.')).toHaveCount(0);
});

test('splits a total of connections by the type of the items they touch', async ({
	page,
	request
}) => {
	const gadget = await makeItemType(request, uniqueName('Gadget'));
	const shop = await makeItemType(request, uniqueName('Shop'));
	const label = uniqueName('Paid to');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			reverse_label: 'Was paid by',
			directional: true,
			attributes_schema: {
				type: 'object',
				properties: { paid: { title: 'Paid', type: 'number' } }
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };

	const first = await makeItem(request, uniqueName('Lamp'), gadget.slug);
	const second = await makeItem(request, uniqueName('Radio'), gadget.slug);
	const seller = await makeItem(request, uniqueName('Corner shop'), shop.slug);
	for (const [from, to, paid] of [
		[first, seller, 10],
		[second, first, 5]
	] as const) {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: from.id, target_id: to.id, type: edgeType.slug, attributes: { paid } }
		});
		expect(res.status(), await res.text()).toBe(201);
	}
	const collection = await makeCollection(request, uniqueName('Totals'));
	await addToCollection(request, collection.id, [first.id, second.id, seller.id]);

	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	const field = dialog.getByLabel('Field');
	const paid = await field
		.locator('option', { hasText: 'connections' })
		.first()
		.getAttribute('value');
	await field.selectOption(paid!);
	await dialog.getByLabel('Show the').selectOption('sum');
	await dialog.getByLabel('Split by').selectOption('type');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();

	const split = totals.getByRole('group', { name: /by item type$/i });
	await expect(split.locator('dd')).toHaveText(['15', '10']);
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/split-connections.png` });
	await page.setViewportSize({ width: 390, height: 800 });
	await page.reload();
	await expect(split.locator('dd')).toHaveText(['15', '10']);
	if (shots) await page.screenshot({ path: `${shots}/split-connections-phone.png` });

	await request.delete(`/api/v1/edge-types/${edgeType.id}`);
});

test('a count of connections can be split by the connection type', async ({ page, request }) => {
	const made: string[] = [];
	const edgeTypes: { slug: string; label: string }[] = [];
	for (const [prefix, reverse] of [
		['Aa lent to', 'Was lent by'],
		['Bb sold to', 'Was sold by']
	]) {
		const label = uniqueName(prefix);
		const created = await request.post('/api/v1/edge-types', {
			data: {
				slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
				label,
				reverse_label: reverse,
				directional: true
			}
		});
		expect(created.status(), await created.text()).toBe(201);
		const body = (await created.json()) as { id: string; slug: string };
		made.push(body.id);
		edgeTypes.push({ slug: body.slug, label });
	}

	const items = [
		await makeItem(request, uniqueName('Lamp')),
		await makeItem(request, uniqueName('Radio')),
		await makeItem(request, uniqueName('Vase'))
	];
	for (const [from, to, type] of [
		[0, 1, 0],
		[1, 2, 0],
		[2, 0, 1]
	] as const) {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: items[from].id, target_id: items[to].id, type: edgeTypes[type].slug }
		});
		expect(res.status(), await res.text()).toBe(201);
	}
	const collection = await makeCollection(request, uniqueName('Totals'));
	await addToCollection(
		request,
		collection.id,
		items.map((item) => item.id)
	);

	await page.goto(`/collections/${collection.id}`);
	const totals = page.getByRole('region', { name: 'Totals' });
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	await dialog.getByLabel('Field').selectOption({ label: 'Number of connections' });
	await dialog.getByLabel('Split by').selectOption('connection');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();

	const split = totals.getByRole('group', { name: /by connection type$/i });
	await expect(split.locator('dt')).toHaveText(edgeTypes.map((t) => t.label));
	await expect(split.locator('dd')).toHaveText(['2', '1']);
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/split-by-connection-type.png` });
	await page.setViewportSize({ width: 390, height: 800 });
	await page.reload();
	await expect(split.locator('dd')).toHaveText(['2', '1']);
	if (shots) await page.screenshot({ path: `${shots}/split-by-connection-type-phone.png` });

	for (const id of made) await request.delete(`/api/v1/edge-types/${id}`);
});
