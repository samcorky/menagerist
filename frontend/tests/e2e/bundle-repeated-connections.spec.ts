import { test, expect } from './fixtures';
import { listAll, ownedData, uniqueName } from './helpers';

const { makeItem, cleanUp } = ownedData();

/** Five purchases from one seller survive being saved as a file and imported again (#1457). */
test('a pair connected twice is connected twice after an export and an import', async ({
	page,
	request
}) => {
	const label = uniqueName('Bought from');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			reverse_label: 'Sold to',
			directional: true,
			attributes_schema: {
				type: 'object',
				properties: { price: { type: 'string', title: 'Price' } }
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	const poster = await makeItem(request, uniqueName('Poster'));
	const shop = await makeItem(request, uniqueName('Corner shop'));
	for (const price of ['£4', '£6']) {
		const made = await request.post('/api/v1/edges/batch', {
			data: {
				source_id: poster.id,
				target_ids: [shop.id],
				type: edgeType.slug,
				attributes: { price },
				again: true
			}
		});
		expect(made.status(), await made.text()).toBe(201);
	}

	const exported = await request.post('/api/v1/bundles/export', {
		data: { item_ids: [poster.id, shop.id] }
	});
	expect(exported.status(), await exported.text()).toBe(200);
	const file = (await exported.json()) as {
		items: { name: string }[];
		connections: { again?: boolean }[];
	};
	expect(file.connections.map((c) => c.again ?? false)).toEqual([false, true]);

	// Import it as copies, so they can be told from the originals.
	const copyOf = (name: string) => `Copy of ${name}`;
	for (const item of file.items) item.name = copyOf(item.name);
	const imported = await request.post('/api/v1/bundles/import', { data: file });
	expect(imported.status(), await imported.text()).toBe(200);

	try {
		const copies = (await listAll<{ id: string; name: string }>(request, '/api/v1/nodes')).filter(
			(n) => n.name === copyOf(poster.name)
		);
		expect(copies).toHaveLength(1);
		await page.goto(`/items/${copies[0].id}`);
		await expect(page.getByText('£4')).toBeVisible();
		await expect(page.getByText('£6')).toBeVisible();
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/bundle-repeated.png`, fullPage: true });
		await page.setViewportSize({ width: 390, height: 800 });
		if (shots) await page.screenshot({ path: `${shots}/bundle-repeated-phone.png` });
	} finally {
		const all = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
		for (const n of all.filter((n) => n.name.startsWith('Copy of ')))
			await request.delete(`/api/v1/nodes/${n.id}`);
		await request.delete(`/api/v1/edge-types/${edgeType.id}`);
	}
});

test.afterEach(async ({ request }) => {
	await cleanUp(request);
});
