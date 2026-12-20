import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Back from an item returns to the list as it was left (#719): the search text is in the address,
 * so the box, the results and the scroll key all come back with it.
 */
test.describe.configure({ mode: 'serial' });

const { makeCollection, makeItem, addToCollection, cleanUp } = ownedData();

test.afterEach(async ({ request }) => cleanUp(request));

test('Back from an item restores a collection search', async ({ page, request }) => {
	test.setTimeout(120_000);
	const prefix = uniqueName('Back').replace(/\W+/g, '');
	const hit = await makeItem(request, `${prefix} Wanted`);
	const other = await makeItem(request, `Unrelated ${prefix.slice(-6)}`);
	const collection = await makeCollection(request, uniqueName('Shelf'));
	await addToCollection(request, collection.id, [hit.id, other.id]);

	await page.goto(`/collections/${collection.id}`);
	const box = page.getByPlaceholder('Search this collection…');
	await box.fill(prefix);
	await expect(page).toHaveURL(new RegExp(`q=${prefix}`));
	await expect(page.getByRole('link', { name: /Unrelated/ })).toHaveCount(0);

	await page.getByRole('link', { name: new RegExp(`${prefix} Wanted`) }).click();
	await expect(page).toHaveURL(/\/items\//);
	// Going back while the item page is still loading is ignored, so wait for it.
	await expect(page.getByText(`${prefix} Wanted`)).toBeVisible();
	await page.goBack();

	await expect(box).toHaveValue(prefix);
	await expect(page.getByRole('link', { name: new RegExp(`${prefix} Wanted`) })).toBeVisible();
	await expect(page.getByRole('link', { name: /Unrelated/ })).toHaveCount(0);
});

test('Back from an item restores the Items page search', async ({ page, request }) => {
	test.setTimeout(120_000);
	const prefix = uniqueName('BackItems').replace(/\W+/g, '');
	await makeItem(request, `${prefix} One`);

	await page.goto('/items');
	const box = page.getByPlaceholder('Search your items…');
	await box.fill(prefix);
	await expect(page).toHaveURL(new RegExp(`q=${prefix}`));

	await page.getByRole('link', { name: new RegExp(`${prefix} One`) }).click();
	await expect(page).toHaveURL(/\/items\/[^?]+$/);
	await expect(page.getByText(`${prefix} One`)).toBeVisible();
	await page.goBack();

	await expect(box).toHaveValue(prefix);
	await expect(page.getByRole('link', { name: new RegExp(`${prefix} One`) })).toBeVisible();

	await box.fill('');
	await expect(page).not.toHaveURL(/q=/);
});
