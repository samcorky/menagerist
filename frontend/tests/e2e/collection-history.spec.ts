import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A collection's History card, closed until asked (#1631). */
const { makeCollection, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('a collection says what was changed and which items joined it', async ({ page, request }) => {
	const name = uniqueName('Watchlist');
	const collection = await makeCollection(request, name);
	const item = await makeItem(request, uniqueName('Some film'));
	const renamed = await request.patch(`/api/v1/collections/${collection.id}`, {
		data: { name: `${name} weekend`, description: 'For Saturday' }
	});
	expect(renamed.ok(), await renamed.text()).toBeTruthy();
	const added = await request.put(`/api/v1/collections/${collection.id}/items`, {
		data: { item_ids: [item.id] }
	});
	expect(added.ok(), await added.text()).toBeTruthy();

	await page.goto(`/collections/${collection.id}`);
	const card = page.getByTestId('collection-history');
	await card.getByRole('button', { name: 'Show' }).click();

	const entries = card.getByRole('listitem');
	await expect(entries.first()).toContainText('Added 1 item');
	await expect(entries.nth(1)).toContainText('Changed');
	await expect(entries.nth(1)).toContainText('Name:');
	await expect(entries.nth(1)).toContainText('Description:');
	await expect(entries.last()).toContainText('Created');
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/desktop-collection-history.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/phone-collection-history.png` });
	}
});

test('an undo puts a collection back, and the items that were added go again', async ({
	page,
	request
}) => {
	const name = uniqueName('Watchlist');
	const collection = await makeCollection(request, name);
	const item = await makeItem(request, uniqueName('Some film'));
	await request.patch(`/api/v1/collections/${collection.id}`, {
		data: { name: `${name} weekend` }
	});
	await request.put(`/api/v1/collections/${collection.id}/items`, {
		data: { item_ids: [item.id] }
	});

	await page.goto(`/collections/${collection.id}`);
	const card = page.getByTestId('collection-history');
	await card.getByRole('button', { name: 'Show' }).click();
	const entries = card.getByRole('listitem');

	await entries.first().getByRole('button', { name: 'Undo this change' }).click();
	await entries.first().getByRole('button', { name: 'Undo', exact: true }).click();
	await expect(entries.first()).toContainText('Took back 1 item');
	const members = await request.get(`/api/v1/nodes?collection=${collection.id}`);
	expect(await members.json()).toHaveLength(0);

	await entries.nth(2).getByRole('button', { name: 'Undo this change' }).click();
	await entries.nth(2).getByRole('button', { name: 'Undo', exact: true }).click();
	await expect(entries.first()).toContainText('Put an earlier change back');
	await expect(page.getByRole('heading', { name, exact: true })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/desktop-collection-undo.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/phone-collection-undo.png` });
	}
});
