import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A quantity field can keep its own list of units, started from a shipped one (#1678). */

const itemIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
});

test('a quantity field picks its unit from a list it started from Mass', async ({
	page,
	request
}) => {
	const label = uniqueName('Parcel');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(label);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Weight');
	await form.getByLabel('Field type').last().selectOption('quantity');

	await expect(form.getByText('Units are typed as text.')).toBeVisible();
	await form.getByLabel('Units', { exact: true }).selectOption({ label: 'Mass' });
	await expect(form.getByText('Items pick one of these.')).toBeVisible();
	await form.getByRole('button', { name: 'Remove oz' }).click();
	await form.getByRole('button', { name: 'Remove lb' }).click();
	await form.getByLabel('Add a unit', { exact: true }).fill('stone');
	await form.getByRole('button', { name: 'Add unit', exact: true }).click();
	await form.getByLabel('stone is worth, in g').fill('6350');

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await form.getByLabel('Add a unit', { exact: true }).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/editor-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await form.getByLabel('Add a unit', { exact: true }).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/editor-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();

	const types = await request.get('/api/v1/node-types?limit=100');
	const type = ((await types.json()) as { slug: string; label: string }[]).find(
		(t) => t.label === label
	);
	expect(type).toBeDefined();
	const made = await request.post('/api/v1/nodes', {
		data: { name: uniqueName('Box'), type: type!.slug }
	});
	const id = ((await made.json()) as { id: string }).id;
	itemIds.push(id);

	await page.goto(`/items/${id}`);
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await page.getByLabel('Weight value').fill('2');
	const unit = page.getByLabel('Weight unit');
	await expect(unit.locator('option')).toHaveText(['Unit', 'g', 'mg', 'kg', 'stone']);
	await unit.selectOption('kg');
	if (shots) {
		await page.screenshot({ path: `${shots}/item-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await unit.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/item-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await page.getByRole('button', { name: 'Save changes', exact: true }).click();
	await expect(page.getByText('2 kg', { exact: true })).toBeVisible();

	// The server holds the list too: a unit outside it is refused.
	const refused = await request.patch(`/api/v1/nodes/${id}`, {
		data: { attributes: { weight: { value: 1, unit: 'furlong' } } }
	});
	expect(refused.status(), await refused.text()).toBe(400);
});
