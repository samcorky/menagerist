import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A search over connections kept as a collection: saved, listed, opened, changed, renamed (#1502). */
const { trackCollection, cleanUp } = ownedData();
const itemIds: string[] = [];
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

const row = (page: Page, text: string) => page.getByRole('row').filter({ hasText: text });

async function shot(page: Page, file: string) {
	const dir = process.env.SHOTS_DIR;
	if (!dir) return;
	await page.waitForTimeout(500);
	await page.screenshot({ path: `${dir}/${file}.png` });
}

async function seed(request: Parameters<typeof cleanUp>[0]) {
	const label = uniqueName('Stars');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', {
		data: { slug, label, directional: true, reverse_label: `${label} in` }
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);
	const suffix = uniqueName('x').replace(/\W+/g, '');
	const item = async (name: string) => {
		const res = await request.post('/api/v1/nodes', { data: { name } });
		expect(res.status(), await res.text()).toBe(201);
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const film = await item(`Dune${suffix}`);
	const names = [`Zendaya${suffix}`, `Chalamet${suffix}`];
	for (const name of names) {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: film, target_id: await item(name), type: slug }
		});
		expect(res.status(), await res.text()).toBe(201);
	}
	return { label, slug, suffix, names };
}

test('a connection search is saved as a collection, found in Collections and kept up to date', async ({
	page,
	request
}) => {
	const seeded = await seed(request);
	const name = uniqueName('Stars list');
	await page.goto(`/library/connections?type=${seeded.slug}`);
	await expect(row(page, seeded.names[0])).toBeVisible();
	await expect(row(page, seeded.names[1])).toBeVisible();

	await page.getByRole('button', { name: 'Save as collection' }).click();
	const save = page.getByRole('dialog', { name: 'Save as collection' });
	await save.getByLabel('Name').fill(name);
	await save.getByRole('button', { name: 'Save smart collection' }).click();

	// It opens on the Connections page with its search as the filter.
	const bar = page.getByRole('region', { name: 'Collection of connections' });
	await expect(bar.getByText(name)).toBeVisible();
	await expect(bar.getByText('2 connections', { exact: true })).toBeVisible();
	await expect(row(page, seeded.names[0])).toBeVisible();
	await expect(page.getByRole('button', { name: 'Save as collection' })).toHaveCount(0);
	const listed = await request.get('/api/v1/collections', { params: { q: name } });
	const [made] = (await listed.json()) as { id: string; kind: string }[];
	expect(made.kind).toBe('connections');
	trackCollection(made.id);
	await shot(page, 'conn-collection-desktop');
	await page.setViewportSize({ width: 360, height: 740 });
	await shot(page, 'conn-collection-phone');
	await page.setViewportSize({ width: 1280, height: 720 });

	// It is listed with the others, and opens from there.
	await page.goto('/collections');
	const card = page.getByRole('link', { name: new RegExp(name) });
	await expect(card).toBeVisible();
	await expect(card).toContainText('Connections');
	await expect(card).toContainText('2 connections');
	await shot(page, 'conn-collection-list');
	await card.click();
	await expect(bar.getByText(name)).toBeVisible();
	await expect(row(page, seeded.names[1])).toBeVisible();

	// Its own page address leads to the same place.
	await page.goto(`/collections/${made.id}`);
	await expect(page.getByRole('region', { name: 'Collection of connections' })).toBeVisible();

	// A new connection of the type is in it; narrowing the filter offers to keep the change.
	const hub = itemIds[0];
	const extra = await request.post('/api/v1/nodes', { data: { name: `Rabban${seeded.suffix}` } });
	const extraId = ((await extra.json()) as { id: string }).id;
	itemIds.push(extraId);
	await request.post('/api/v1/edges', {
		data: { source_id: hub, target_id: extraId, type: seeded.slug }
	});
	await page.reload();
	await expect(bar.getByText('3 connections', { exact: true })).toBeVisible();
	await page.getByLabel('Search connections').fill(seeded.names[0]);
	await expect(row(page, seeded.names[1])).toHaveCount(0);
	await bar.getByRole('button', { name: 'Save these conditions' }).click();
	await expect(page.getByText('Conditions saved')).toBeVisible();
	await expect(bar.getByRole('button', { name: 'Save these conditions' })).toHaveCount(0);
	await expect(bar.getByText('1 connection', { exact: true })).toBeVisible();

	await bar.getByRole('button', { name: 'Rename' }).click();
	const rename = page.getByRole('dialog', { name: 'Rename collection' });
	const renamed = `${name} renamed`;
	await rename.getByLabel('Name').fill(renamed);
	await rename.getByRole('button', { name: 'Rename' }).click();
	await expect(bar.getByText(renamed)).toBeVisible();

	await bar.getByRole('button', { name: 'Delete' }).click();
	await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
	await expect(page.getByText('Collection deleted')).toBeVisible();
	await expect(page).toHaveURL(/\/library\/connections$/);
});

test('a collection of connections is not offered as a place to add items', async ({
	page,
	request
}) => {
	const seeded = await seed(request);
	const name = uniqueName('Only connections');
	const made = await request.post('/api/v1/collections', {
		data: {
			name,
			kind: 'connections',
			definition: {
				v: 1,
				where: { op: 'and', children: [{ kind: 'type', in: [seeded.slug] }] },
				sort: []
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	trackCollection(((await made.json()) as { id: string }).id);

	await page.goto(`/items/${itemIds[0]}`);
	await page.getByRole('button', { name: /Add to collection/ }).click();
	await expect(page.getByRole('dialog').getByText(name)).toHaveCount(0);
});
