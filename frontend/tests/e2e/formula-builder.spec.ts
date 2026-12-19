import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A collector defines a field that is worked out from others, by choosing, not typing (#128). */

test('an age is defined from a birthday in the field editor and worked out on an item', async ({
	page,
	request
}) => {
	const label = uniqueName('Person');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(label);

	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Born');
	await form.getByLabel('Field type').last().selectOption('partialdate');

	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Age');
	await form.getByLabel('Field type').last().selectOption('computed');

	// Nothing is worked out until the formula is finished.
	await expect(form.getByText('Fill in every place to finish the formula.')).toBeVisible();
	await form.getByLabel('Work out: calculation').selectOption('age');
	await form.getByLabel('Born or made on: what to use').selectOption('field');
	await form.getByLabel('Born or made on: field').selectOption({ label: 'Born' });
	await expect(
		form.getByText('Works out the age in years from Born, which is a number.')
	).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await form.getByText('Works out the age in years').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/builder-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await form.getByLabel('Work out: calculation').scrollIntoViewIfNeeded();
		await page.mouse.wheel(0, 120);
		await page.screenshot({ path: `${shots}/builder-phone.png` });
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
		data: { name: uniqueName('Ada'), type: type!.slug, attributes: { born: '1986-01-01' } }
	});
	expect(made.status(), await made.text()).toBe(201);
	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	const age = page.getByText('Age', { exact: true }).locator('xpath=..');
	await expect(age).toContainText(String(new Date().getFullYear() - 1986 - 0).slice(0, 2));
});

test('a calculation inside a calculation, and switching one keeps what still fits', async ({
	page
}) => {
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(uniqueName('Sums'));
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Size');
	await form.getByLabel('Field type').last().selectOption('number');
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Double');
	await form.getByLabel('Field type').last().selectOption('computed');

	await form.getByLabel('Work out: calculation').selectOption('add');
	await form.getByLabel('First: what to use').selectOption('field');
	await form.getByLabel('First: field').selectOption({ label: 'Size' });
	await form.getByLabel('Second: what to use').selectOption('literal');
	await form.getByLabel('Second: number').fill('5');
	await expect(form.getByText('Works out Size plus 5, which is a number.')).toBeVisible();

	await form.getByLabel('Work out: calculation').selectOption('multiply');
	await expect(form.getByText('Works out Size times 5, which is a number.')).toBeVisible();

	await form.getByLabel('First: what to use').selectOption('call');
	await form.getByLabel('First: calculation').selectOption('round');
	await expect(form.getByText('Fill in every place to finish the formula.')).toBeVisible();
});

test('a connection type does not offer worked-out fields', async ({ page }) => {
	await page.goto('/library/connection-types');
	await page
		.getByRole('button', { name: /New connection type/ })
		.first()
		.click();
	const form = page.getByRole('dialog');
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	const options = await form.getByLabel('Field type').last().locator('option').allTextContents();
	expect(options).not.toContain('Worked out');
	expect(options).toContain('Number');
});
