import { test, expect, type APIRequestContext } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Totals on Home: taken over every item, kept per person, and editable from the block. The
 * database is shared, so the items are priced in a currency no other spec uses (the ISO test
 * code XTS), and the saved choice is cleared afterwards.
 */
test.describe.configure({ mode: 'serial' });

const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	await request.delete('/api/v1/me/settings/home.totals');
	await cleanUp(request);
});

async function pricedItems(request: APIRequestContext) {
	const type = await makeItemType(request, uniqueName('Widget'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					price: { title: 'Price', type: 'object', 'x-menagerist': { kind: 'money' } }
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	for (const value of [10, 5.5]) {
		const item = await makeItem(request, uniqueName('Thing'), type.slug);
		const res = await request.patch(`/api/v1/nodes/${item.id}`, {
			data: { attributes: { price: { value, currency: 'XTS' } } }
		});
		expect(res.ok(), await res.text()).toBeTruthy();
	}
	return type;
}

test('shows the totals the person chose, one value per currency', async ({ page, request }) => {
	const type = await pricedItems(request);
	const saved = await request.patch('/api/v1/me/settings', {
		data: {
			values: {
				'home.totals': {
					automatic: false,
					measures: [{ fn: 'sum', type: type.slug, key: 'price' }]
				}
			}
		}
	});
	expect(saved.ok(), await saved.text()).toBeTruthy();

	await page.goto('/');

	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals.getByRole('heading', { name: 'Totals' })).toBeVisible();
	await expect(totals.getByText('Total price', { exact: true })).toBeVisible();
	await expect(totals).toContainText('XTS 15.50');
	await page.screenshot({ path: test.info().outputPath('home-totals.png') });
});

test('adds a total from Home and keeps it after a reload', async ({ page, request }) => {
	const type = await pricedItems(request);
	await request.patch('/api/v1/me/settings', {
		data: { values: { 'home.totals': { automatic: false, measures: [] } } }
	});

	await page.goto('/');
	const totals = page.getByRole('region', { name: 'Totals' });
	await expect(totals).toContainText('No totals shown.');
	await page.screenshot({ path: test.info().outputPath('home-totals-empty.png') });
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a total' });
	await dialog.getByLabel('Field').selectOption(`${type.slug}/price`);
	// The first function offered depends on which field is listed first, so choose the sum.
	await dialog.getByLabel('Show the').selectOption('sum');
	await dialog.getByRole('button', { name: 'Add total' }).click();
	await expect(page.getByText('Total added')).toBeVisible();
	await expect(totals).toContainText('XTS 15.50');

	await page.reload();
	await expect(page.getByRole('region', { name: 'Totals' })).toContainText('XTS 15.50');

	await page
		.getByRole('region', { name: 'Totals' })
		.getByRole('button', { name: 'Edit totals' })
		.click();
	await page.getByRole('button', { name: 'Use automatic totals' }).click();
	await expect(page.getByRole('button', { name: 'Use automatic totals' })).toHaveCount(0);
});
