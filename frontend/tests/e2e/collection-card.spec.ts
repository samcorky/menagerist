import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A collection's card keeps its badge whole however long the name is (#1086). */
const { makeCollection, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('a long collection name never pushes the Smart badge off its card', async ({
	page,
	request
}) => {
	const name = uniqueName('People I Have Got Autographs In Person At Every Convention Since');
	const made = await makeCollection(request, name);
	const turned = await request.post('/api/v1/collections', {
		data: { name: `${name} smart`, definition: { v: 1, where: null, sort: [] } }
	});
	expect(turned.status(), await turned.text()).toBe(201);
	const smart = (await turned.json()) as { id: string };

	for (const width of [390, 1280]) {
		await page.setViewportSize({ width, height: 800 });
		await page.goto('/collections');
		const card = page.locator('main [data-slot="card"]').filter({ hasText: `${name} smart` });
		const badge = card.getByText('Smart', { exact: true });
		await expect(badge).toBeVisible();
		const [outer, inner] = await Promise.all([card.boundingBox(), badge.boundingBox()]);
		expect(inner!.x + inner!.width).toBeLessThanOrEqual(outer!.x + outer!.width);
	}
	await request.delete(`/api/v1/collections/${smart.id}`);
	expect(made.id).toBeTruthy();
});
