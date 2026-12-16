import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeItem, cleanUp } = ownedData();

/** A list found by text on a connection says which connection held it (#1354). */
test('the Items page says which connection held the text it found an item by', async ({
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
				properties: { note: { type: 'string', title: 'Note' } }
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	const poster = await makeItem(request, uniqueName('Poster'));
	const shop = await makeItem(request, uniqueName('Corner shop'));
	const word = uniqueName('Signedcopy').replace(/[^a-z0-9]/gi, '');
	const edge = await request.post('/api/v1/edges', {
		data: {
			source_id: poster.id,
			target_id: shop.id,
			type: edgeType.slug,
			attributes: { note: word }
		}
	});
	expect(edge.status(), await edge.text()).toBe(201);
	const edgeId = ((await edge.json()) as { id: string }).id;

	try {
		await page.goto(`/items?q=${word}`);
		await expect(page.getByText(`Connection to ${shop.name}: ${word}`)).toBeVisible();
		await expect(page.getByText(`Connection to ${poster.name}: ${word}`)).toBeVisible();
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/list-connection.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		if (shots) await page.screenshot({ path: `${shots}/list-connection-phone.png` });
	} finally {
		await request.delete(`/api/v1/edges/${edgeId}`);
		await request.delete(`/api/v1/edge-types/${edgeType.id}`);
	}
});

test.afterEach(async ({ request }) => {
	await cleanUp(request);
});
