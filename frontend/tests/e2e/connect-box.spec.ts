import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** The connect box on an item's page (#1041, #1052). */
const { makeItem, makeItemType, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

test('two items with the same name are picked one after the other and connected together', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Sig').replace(/\W+/g, '');
	const signature = await makeItemType(request, `${stamp} Signature`);
	const poster = await makeItem(request, `${stamp} Poster`);
	const name = `${stamp} Val Kilmer`;
	await makeItem(request, name, signature.slug);
	await makeItem(request, name, signature.slug);
	const res = await request.post('/api/v1/edge-types', {
		data: { slug: `${stamp.toLowerCase()}-signed`, label: `${stamp} Signed` }
	});
	expect(res.status(), await res.text()).toBe(201);
	const signed = (await res.json()) as { id: string; slug: string; label: string };
	edgeTypeIds.push(signed.id);

	await page.goto(`/items/${poster.id}`);
	const connection = page.getByLabel('Connection', { exact: true });
	await connection.fill(signed.label);
	await page.getByRole('button', { name: signed.label, exact: true }).click();
	// The chosen relationship shows by its name, not its slug.
	await expect(connection).toHaveValue(signed.label);

	const search = page.getByPlaceholder('Search items…');
	await search.fill(name);
	const offered = page.getByRole('button', { name: new RegExp(`^${name}`) });
	await expect(offered).toHaveCount(2);
	// The list shows whole on desktop, not cut off by the card it opens from.
	const list = offered.last();
	await expect(list).toBeInViewport();
	const card = page.getByText('Connected to').locator('xpath=ancestor::*[@data-slot="card"][1]');
	expect(await card.evaluate((el) => getComputedStyle(el).overflow)).toBe('visible');
	// Each result names its type, so the two can be told from other items.
	await expect(offered.first().getByTestId('item-type-badge')).toContainText(signature.label);
	await offered.first().click();
	// The list stays open with the one left, so it is picked straight after.
	await expect(offered).toHaveCount(1);
	await offered.first().click();
	await expect(page.getByRole('button', { name: `Remove ${name}` })).toHaveCount(2);
	await expect(connection).toHaveValue(signed.label);

	await page.getByRole('button', { name: 'Connect items' }).click();
	await expect(page.getByText('2 items connected')).toBeVisible();
	const edges = await (await request.get(`/api/v1/edges?node_id=${poster.id}`)).json();
	expect(edges.filter((e: { type: string }) => e.type === signed.slug)).toHaveLength(2);

	// Both show as cards under the relationship, each naming its type (#1042).
	const group = page.getByRole('region', { name: new RegExp(`^${signed.label}`) });
	await expect(group.getByTestId('connection-card')).toHaveCount(2);
	await expect(group.getByTestId('item-type-badge').first()).toContainText(signature.label);
	// Each card fills its column, however long the name on it.
	const spare = await group
		.getByTestId('connection-card')
		.evaluateAll((cards) => cards.map((c) => c.parentElement!.clientWidth - c.clientWidth));
	for (const gap of spare) expect(Math.abs(gap)).toBeLessThanOrEqual(2);
	// Add starts the connect box with that relationship chosen.
	await connection.fill('');
	await group.getByRole('button', { name: /^Add/ }).click();
	await expect(connection).toHaveValue(signed.label);
	await expect(search).toBeFocused();
});

test('an item that does not exist yet is created from the connect box and connected', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Make').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const signature = await makeItem(request, `${stamp} Val Kilmer`);
	const res = await request.post('/api/v1/edge-types', {
		data: {
			slug: `${stamp.toLowerCase()}-by`,
			label: `${stamp} Signed by`,
			target_types: [person.slug]
		}
	});
	expect(res.status(), await res.text()).toBe(201);
	const by = (await res.json()) as { id: string; slug: string; label: string };
	edgeTypeIds.push(by.id);

	await page.goto(`/items/${signature.id}`);
	await page.getByLabel('Connection', { exact: true }).fill(by.label);
	await page.getByRole('button', { name: by.label, exact: true }).click();
	// With nothing typed, this item's own name is offered, as the one type the end allows.
	await page.getByPlaceholder('Search items…').focus();
	const create = page.getByRole('button', {
		name: `Create “${signature.name}” as ${person.label}`
	});
	await create.click();
	await expect(page).toHaveURL(new RegExp(signature.id));
	await expect(page.getByRole('button', { name: `Remove ${signature.name}` })).toBeVisible();

	await page.getByPlaceholder('Search items…').blur();
	await page.getByRole('button', { name: 'Connect item', exact: true }).click();
	const group = page.getByRole('region', { name: new RegExp(`^${by.label}`) });
	await expect(group.getByTestId('item-type-badge')).toContainText(person.label);

	const edges = (await (await request.get(`/api/v1/edges?node_id=${signature.id}`)).json()) as {
		type: string;
		target_id: string;
	}[];
	const made = edges.find((e) => e.type === by.slug)!.target_id;
	const item = await (await request.get(`/api/v1/nodes/${made}`)).json();
	expect(item).toMatchObject({ name: signature.name, type: person.slug });
	await request.delete(`/api/v1/nodes/${made}`);
});

test('a relationship can be connected from its other end (#1078)', async ({ page, request }) => {
	const stamp = uniqueName('Rev').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const signature = await makeItemType(request, `${stamp} Signature`);
	const name = `${stamp} James Tolkan`;
	const autograph = await makeItem(request, name, signature.slug);
	const res = await request.post('/api/v1/edge-types', {
		data: {
			slug: `${stamp.toLowerCase()}-signed`,
			label: `${stamp} Signed`,
			reverse_label: `${stamp} Autographed by`,
			directional: true,
			source_types: [person.slug],
			target_types: [signature.slug]
		}
	});
	expect(res.status(), await res.text()).toBe(201);
	const signed = (await res.json()) as { id: string; slug: string };
	edgeTypeIds.push(signed.id);

	await page.goto(`/items/${autograph.id}`);
	const connection = page.getByLabel('Connection', { exact: true });
	await connection.fill(stamp);
	// Only the reading a signature can start is offered.
	await expect(page.getByRole('button', { name: `${stamp} Signed`, exact: true })).toHaveCount(0);
	await page.getByRole('button', { name: `${stamp} Autographed by` }).click();
	await expect(connection).toHaveValue(`${stamp} Autographed by`);
	await page.getByPlaceholder('Search items…').focus();
	await page.getByRole('button', { name: `Create “${name}” as ${person.label}` }).click();
	await page.getByPlaceholder('Search items…').blur();
	await page.getByRole('button', { name: 'Connect item', exact: true }).click();

	const group = page.getByRole('region', { name: new RegExp(`^${stamp} Autographed by`) });
	await expect(group.getByTestId('item-type-badge')).toContainText(person.label);
	const edges = (await (await request.get(`/api/v1/edges?node_id=${autograph.id}`)).json()) as {
		type: string;
		source_id: string;
		target_id: string;
	}[];
	const edge = edges.find((e) => e.type === signed.slug)!;
	// The person signed the signature, not the other way round.
	expect(edge.target_id).toBe(autograph.id);

	// Add on the incoming group starts the same reading again.
	await connection.fill('');
	await group.getByRole('button', { name: /^Add/ }).click();
	await expect(connection).toHaveValue(`${stamp} Autographed by`);
	await request.delete(`/api/v1/nodes/${edge.source_id}`);
});
