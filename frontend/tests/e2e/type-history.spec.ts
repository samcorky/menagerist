import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** An item type's and a connection type's History card, closed until asked (#1330). */
const { makeItemType, cleanUp } = ownedData();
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
