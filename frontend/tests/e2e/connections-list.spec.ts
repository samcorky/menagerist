import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Every connection in one list, narrowed by its type or by one of its items (#1470). */
const { cleanUp } = ownedData();
const itemIds: string[] = [];
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

test('lists connections and narrows them by type and by item', async ({ page, request }) => {
	const makeType = async (label: string, reverse?: string) => {
		const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
		const res = await request.post('/api/v1/edge-types', {
			data: { slug, label, directional: true, reverse_label: reverse ?? null }
		});
		expect(res.status(), await res.text()).toBe(201);
		edgeTypeIds.push(((await res.json()) as { id: string }).id);
		return { slug, label };
	};
	const makeItem = async (name: string) => {
		const res = await request.post('/api/v1/nodes', { data: { name } });
		expect(res.status(), await res.text()).toBe(201);
		const item = (await res.json()) as { id: string };
		itemIds.push(item.id);
		return item.id;
	};
	const connect = async (source: string, target: string, type: string) => {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: source, target_id: target, type }
		});
		expect(res.status(), await res.text()).toBe(201);
	};

	const signed = await makeType(uniqueName('Signed by'), 'Signed for');
	const bought = await makeType(uniqueName('Bought from'));
	const book = uniqueName('Book');
	const author = uniqueName('Author');
	const shop = uniqueName('Shop');
	const [bookId, authorId, shopId] = await Promise.all([
		makeItem(book),
		makeItem(author),
		makeItem(shop)
	]);
	await connect(bookId, authorId, signed.slug);
	await connect(bookId, shopId, bought.slug);

	await page.goto('/library/connections');
	await expect(page.getByRole('heading', { name: 'Connections' })).toBeVisible();

	// Narrowed to one type, only its connection remains.
	await page.getByLabel('Connection type').selectOption(signed.slug);
	const rows = page.getByRole('row').filter({ hasText: book });
	await expect(rows).toHaveCount(1);
	await expect(rows.first()).toContainText(author);
	await expect(rows.first()).toContainText(signed.label);
	// It says which way it runs and how the other end reads it.
	await expect(rows.first()).toContainText('Read the other way: Signed for');
	await expect(page.getByRole('row').filter({ hasText: shop })).toHaveCount(0);

	// Searching finds a connection by an item at either end, and by its type.
	await page.getByLabel('Connection type').selectOption('');
	await page.getByLabel('Search connections').fill(author);
	await expect(page.getByRole('row').filter({ hasText: author })).toHaveCount(1);
	await expect(page.getByRole('row').filter({ hasText: shop })).toHaveCount(0);
	await page.getByLabel('Search connections').fill(bought.slug);
	await expect(page.getByRole('row').filter({ hasText: shop })).toHaveCount(1);
	await expect(page.getByRole('row').filter({ hasText: author })).toHaveCount(0);

	// Narrowed to one item, every connection it is in.
	await page.goto(`/library/connections?item=${shopId}`);
	await expect(
		page.getByRole('button', { name: new RegExp(`Connections of ${shop}`) })
	).toBeVisible();
	await expect(page.getByRole('row').filter({ hasText: shop })).toHaveCount(1);
	await expect(page.getByRole('row').filter({ hasText: author })).toHaveCount(0);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.goto(`/library/connections?item=${bookId}`);
		await expect(page.getByRole('row').filter({ hasText: shop })).toHaveCount(1);
		await page.screenshot({ path: `${shots}/connections-desktop.png` });
		await page.setViewportSize({ width: 390, height: 780 });
		await page.screenshot({ path: `${shots}/connections-phone.png` });
	}
});
