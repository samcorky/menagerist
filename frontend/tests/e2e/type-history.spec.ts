import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** An item type's and a connection type's History card, closed until asked (#1330). */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('an item type says which fields were added, changed and removed', async ({
	page,
	request
}) => {
	const label = uniqueName('Gadget');
	const type = await makeItemType(request, label);
	const first = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: { region: { type: 'string', title: 'Region' } }
			}
		}
	});
	expect(first.ok(), await first.text()).toBeTruthy();
	const second = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			label: `${label} kit`,
			attributes_schema: {
				type: 'object',
				properties: { region: { type: 'string', title: 'Area' } }
			}
		}
	});
	expect(second.ok(), await second.text()).toBeTruthy();

	await page.goto('/library/item-types');
	const row = page.getByRole('listitem').filter({ hasText: label });
	await row.getByRole('button', { name: 'Edit item type' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit item type' });
	const card = dialog.getByTestId('type-history');
	await card.scrollIntoViewIfNeeded();
	await card.getByRole('button', { name: 'Show' }).click();

	const entries = card.getByRole('listitem');
	await expect(entries).toHaveCount(3);
	await expect(entries.nth(0)).toContainText('Changed');
	await expect(entries.nth(0)).toContainText(`Name: ${label}`);
	await expect(entries.nth(0)).toContainText(`${label} kit`);
	await expect(entries.nth(0)).toContainText('Field Area');
	await expect(entries.nth(0)).toContainText('title: Region to Area');
	await expect(entries.nth(1)).toContainText('Field Region');
	await expect(entries.nth(1)).toContainText('Added');
	await expect(entries.nth(2)).toContainText('Created');

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.screenshot({ path: `${shots}/desktop-type-history.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/phone-type-history.png` });
	}
});

test('a connection type has its history too', async ({ page, request }) => {
	const label = uniqueName('Wrote');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', { data: { slug, label } });
	expect(made.ok(), await made.text()).toBe(true);
	const type = (await made.json()) as { id: string };
	const renamed = await request.patch(`/api/v1/edge-types/${type.id}`, {
		data: { label: `${label} again` }
	});
	expect(renamed.ok(), await renamed.text()).toBe(true);

	await page.goto('/library/connection-types');
	const row = page.getByRole('listitem').filter({ hasText: label });
	await row.getByRole('button', { name: 'Edit connection type' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit connection type' });
	const card = dialog.getByTestId('type-history');
	await card.scrollIntoViewIfNeeded();
	await card.getByRole('button', { name: 'Show' }).click();

	const entries = card.getByRole('listitem');
	await expect(entries).toHaveCount(2);
	await expect(entries.nth(0)).toContainText(`${label} again`);
	await expect(entries.nth(1)).toContainText('Created');

	await request.delete(`/api/v1/edge-types/${type.id}`);
});

test('a change to an item type can be undone from its history', async ({ page, request }) => {
	const label = uniqueName('Gadget undo');
	const type = await makeItemType(request, label);
	const renamed = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { label: `${label} kit`, description: 'Handy things' }
	});
	expect(renamed.ok(), await renamed.text()).toBeTruthy();

	await page.goto('/library/item-types');
	const row = page.getByRole('listitem').filter({ hasText: `${label} kit` });
	await row.getByRole('button', { name: 'Edit item type' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit item type' });
	const card = dialog.getByTestId('type-history');
	await card.scrollIntoViewIfNeeded();
	await card.getByRole('button', { name: 'Show' }).click();
	const newest = card.getByRole('listitem').first();
	await newest.getByRole('button', { name: 'Undo this change' }).click();
	const shots = process.env.SHOTS_DIR;
	if (shots) await card.screenshot({ path: `${shots}/desktop-type-history-undo.png` });
	await newest.getByRole('button', { name: 'Undo', exact: true }).click();

	await expect(page.getByText('Put back')).toBeVisible();
	const stored = await request.get(`/api/v1/node-types/${type.id}`);
	const body = (await stored.json()) as { label: string; description: string | null };
	expect(body.label).toBe(label);
	expect(body.description ?? '').toBe('');

	// The editor closes, so it cannot be saved over what was just put back, and the
	// type's own history shows the undo.
	await expect(dialog).toBeHidden();
	await page
		.getByRole('listitem')
		.filter({ hasText: label })
		.first()
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const again = page.getByRole('dialog', { name: 'Edit item type' }).getByTestId('type-history');
	await again.scrollIntoViewIfNeeded();
	await again.getByRole('button', { name: 'Show' }).click();
	await expect(again.getByRole('listitem').first()).toContainText('Put an earlier change back');
	if (shots) {
		await page.setViewportSize({ width: 360, height: 740 });
		await again.scrollIntoViewIfNeeded();
		await again.screenshot({ path: `${shots}/phone-type-history-undo.png` });
	}
});

test('a deleted item type comes back with its items from the toast', async ({ page, request }) => {
	const label = uniqueName('Gadget gone');
	const type = await makeItemType(request, label);
	const slug = (type as { slug: string }).slug;
	const item = await makeItem(request, uniqueName('Gadget item'));
	const typed = await request.patch(`/api/v1/nodes/${item.id}`, { data: { type: slug } });
	expect(typed.ok(), await typed.text()).toBeTruthy();

	await page.goto('/library/item-types');
	const row = page.getByRole('listitem').filter({ hasText: label });
	await row.getByRole('button', { name: 'Delete item type' }).click();
	await page.getByRole('button', { name: 'Delete anyway' }).click();
	const shots = process.env.SHOTS_DIR;
	await expect(page.getByText('Item type deleted')).toBeVisible();
	if (shots) await page.screenshot({ path: `${shots}/desktop-type-delete-undo.png` });
	await page.getByRole('button', { name: 'Undo' }).click();

	await expect(page.getByText('Item type put back')).toBeVisible();
	await expect(page.getByRole('listitem').filter({ hasText: label })).toBeVisible();
	const stored = await request.get(`/api/v1/nodes/${item.id}`);
	expect(((await stored.json()) as { type: string | null }).type).toBe(slug);
	if (shots) {
		await page.setViewportSize({ width: 360, height: 740 });
		await page.screenshot({ path: `${shots}/phone-type-delete-undo.png` });
	}
});
