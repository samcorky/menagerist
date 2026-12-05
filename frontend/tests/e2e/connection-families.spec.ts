import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Grouping related connection types under a parent, from the editor to the item page (#1106). */
const { cleanUp, makeItem } = ownedData();
const kindIds: string[] = [];

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	// Subtypes first: a parent with subtypes cannot be deleted.
	for (const id of kindIds.splice(0).reverse()) await request.delete(`/api/v1/edge-types/${id}`);
});

async function makeKind(request: APIRequestContext, label: string, data: object = {}) {
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const res = await request.post('/api/v1/edge-types', { data: { slug, label, ...data } });
	expect(res.status(), await res.text()).toBe(201);
	const created = (await res.json()) as { id: string };
	kindIds.push(created.id);
	return { id: created.id, slug, label };
}

test('a connection type becomes a subtype and its connections show under the parent', async ({
	page,
	request
}) => {
	const family = await makeKind(request, uniqueName('Family'), { directional: false });
	const parentOf = await makeKind(request, uniqueName('Parent of'));
	const partner = await makeKind(request, uniqueName('Partner of'), {
		directional: false,
		parent: family.slug
	});

	await page.goto('/library/connection-types');
	const row = page.getByRole('listitem').filter({ hasText: parentOf.label }).first();
	await row.getByRole('button', { name: 'Edit relationship type' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit relationship type' });
	await dialog.getByLabel('Subtype of').selectOption({ label: family.label });
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText(`${family.label} › ${parentOf.label}`)).toBeVisible();

	const ann = await makeItem(request, uniqueName('Ann'));
	const bob = await makeItem(request, uniqueName('Bob'));
	const cat = await makeItem(request, uniqueName('Cat'));
	for (const [type, target] of [
		[parentOf.slug, cat.id],
		[partner.slug, bob.id]
	]) {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: ann.id, target_id: target, type }
		});
		expect(res.status(), await res.text()).toBe(201);
	}

	await page.goto(`/items/${ann.id}`);

	const section = page.getByRole('region', { name: new RegExp(`^${family.label}`) });
	await expect(section.getByRole('heading', { level: 4 })).toHaveCount(2);
	await expect(section).toContainText(cat.name);
	await expect(section).toContainText(bob.name);
});
