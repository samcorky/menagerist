import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A link field whose address ends in a file offers Save a copy; the server is answered by the
 * page, so nothing is fetched from the internet.
 */
const { cleanUp } = ownedData();
const made: { types: string[]; items: string[] } = { types: [], items: [] };
test.afterEach(async ({ request }) => {
	for (const id of made.items) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of made.types) await request.delete(`/api/v1/node-types/${id}`);
	made.items = [];
	made.types = [];
	await cleanUp(request);
});

const DATASHEET = 'https://www.ti.com/lit/ds/symlink/na555.pdf';
const PRODUCT = 'https://www.digikey.co.uk/en/products/detail/texas-instruments/NE555P/277057';

async function part(request: import('@playwright/test').APIRequestContext) {
	const label = uniqueName('Part');
	const type = await request.post('/api/v1/node-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			attributes_schema: {
				type: 'object',
				properties: {
					datasheet: { type: 'string', format: 'uri', title: 'Datasheet' },
					product_page: { type: 'string', format: 'uri', title: 'Product page' }
				}
			}
		}
	});
	expect(type.status()).toBe(201);
	const { id: typeId, slug } = (await type.json()) as { id: string; slug: string };
	made.types.push(typeId);
	const item = await request.post('/api/v1/nodes', {
		data: {
			name: 'NE555P',
			type: slug,
			attributes: { datasheet: DATASHEET, product_page: PRODUCT }
		}
	});
	expect(item.status()).toBe(201);
	const { id } = (await item.json()) as { id: string };
	made.items.push(id);
	return id;
}

for (const [name, size, file] of [
	['a desktop window', { width: 1000, height: 700 }, 'save-link-copy-desktop'],
	['a phone', { width: 390, height: 760 }, 'save-link-copy-phone']
] as const) {
	test(`a datasheet link offers a copy, and a product page does not, on ${name}`, async ({
		page,
		request
	}) => {
		await page.setViewportSize(size);
		const id = await part(request);
		let sent: unknown = null;
		await page.route('**/api/v1/media/attachments/fetch', async (route) => {
			sent = route.request().postDataJSON();
			await route.fulfill({
				status: 201,
				json: {
					id: '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21',
					asset_id: '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e22',
					target_type: 'node',
					target_id: id,
					attribute_key: null,
					field_key: null,
					created_at: '2026-12-29T10:00:00Z',
					taken_at: null
				}
			});
		});

		await page.goto(`/items/${id}`);
		const save = page.getByRole('button', { name: 'Save a copy of Datasheet to Files' });
		await expect(save).toBeVisible();
		await expect(page.getByRole('button', { name: /Save a copy of Product page/ })).toHaveCount(0);
		await save.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/${file}.png` });

		await save.click();
		await expect(page.getByText('Saved a copy to Files')).toBeVisible();
		expect(sent).toEqual({ target_id: id, field: 'datasheet' });
	});
}

test('a link that is a web page says so', async ({ page, request }) => {
	const id = await part(request);
	await page.route('**/api/v1/media/attachments/fetch', (route) =>
		route.fulfill({
			status: 400,
			contentType: 'application/problem+json',
			json: {
				type: 'about:blank',
				title: 'Bad Request',
				status: 400,
				detail: 'That address is a web page, not a file.'
			}
		})
	);

	await page.goto(`/items/${id}`);
	await page.getByRole('button', { name: 'Save a copy of Datasheet to Files' }).click();

	await expect(page.getByText("Couldn't save a copy")).toBeVisible();
	await expect(page.getByText('That address is a web page, not a file.')).toBeVisible();
});
