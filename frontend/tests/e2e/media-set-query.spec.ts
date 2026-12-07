import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext } from './fixtures';
import { uniqueName } from './helpers';

/** Filtering items by what media they hold in a set (#1207). */
const typeIds: string[] = [];
const itemIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of typeIds.splice(0)) await request.delete(`/api/v1/node-types/${id}`);
});

const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

const token = (children: unknown[]) =>
	Buffer.from(JSON.stringify({ v: 1, where: { op: 'and', children }, sort: [] })).toString(
		'base64url'
	);

async function seed(request: APIRequestContext) {
	const label = uniqueName('Keepsake');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const set = (title: string) => ({ type: 'null', title, 'x-menagerist': { kind: 'media' } });
	const made = await request.post('/api/v1/node-types', {
		data: {
			slug,
			label,
			attributes_schema: {
				type: 'object',
				properties: { box: set('Photos of the box'), receipts: set('Receipt scans') }
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	typeIds.push(((await made.json()) as { id: string }).id);

	const item = async (name: string) => {
		const res = await request.post('/api/v1/nodes', { data: { name, type: slug } });
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const names = {
		boxed: uniqueName('Boxed'),
		receipted: uniqueName('Receipted'),
		bare: uniqueName('Bare')
	};
	const boxed = await item(names.boxed);
	const receipted = await item(names.receipted);
	await item(names.bare);
	const attach = async (id: string, file: string, type: string, body: Buffer, key: string) => {
		const res = await request.post('/api/v1/media/attachments', {
			multipart: {
				file: { name: file, mimeType: type, buffer: body },
				target_type: 'node',
				target_id: id,
				field_key: key
			}
		});
		expect(res.status(), await res.text()).toBeLessThan(300);
	};
	await attach(boxed, 'front.jpg', 'image/jpeg', picture('cover-landscape.jpg'), 'box');
	await attach(receipted, 'till.txt', 'text/plain', Buffer.from('till'), 'receipts');
	return { slug, names };
}

const link = (page: import('./fixtures').Page, name: string) =>
	page.getByRole('link', { name, exact: false });

test('items are filtered by the media they hold in a set', async ({ page, request }) => {
	const { slug, names } = await seed(request);
	const ofType = { kind: 'type', in: [slug] };

	await page.goto(`/items?f=${token([ofType, { kind: 'media', mode: 'has', field: 'box' }])}`);
	await expect(link(page, names.boxed).first()).toBeVisible();
	await expect(link(page, names.receipted)).toHaveCount(0);
	await expect(link(page, names.bare)).toHaveCount(0);

	// "No receipts" keeps the item that has a picture only in another set.
	await page.goto(
		`/items?f=${token([ofType, { kind: 'media', mode: 'none', field: 'receipts' }])}`
	);
	await expect(link(page, names.boxed).first()).toBeVisible();
	await expect(link(page, names.bare).first()).toBeVisible();
	await expect(link(page, names.receipted)).toHaveCount(0);
});

test('the filter row offers the sets and says which is chosen', async ({ page, request }) => {
	const { slug, names } = await seed(request);
	const query = [
		{ kind: 'type', in: [slug] },
		{ kind: 'media', mode: 'has', field: 'receipts' }
	];

	await page.goto(`/items?f=${token(query)}`);
	await expect(link(page, names.receipted).first()).toBeVisible();
	await expect(page.getByRole('list', { name: 'Active filters' })).toContainText(
		'Has media in Receipt scans'
	);

	await page
		.getByRole('button', { name: /Filters/ })
		.first()
		.click();
	const dialog = page.getByRole('dialog');
	const choice = dialog.getByLabel('Condition 2, set');
	await expect(choice).toHaveValue('receipts');
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/filter-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/filter-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await choice.selectOption({ label: 'in Photos of the box' });
	await dialog.getByRole('button', { name: 'Done' }).click();

	await expect(link(page, names.boxed).first()).toBeVisible();
	await expect(link(page, names.receipted)).toHaveCount(0);
});

test('items are filtered by whether a picture is their cover', async ({ page, request }) => {
	const { slug, names } = await seed(request);
	const ofType = { kind: 'type', in: [slug] };
	// One of the items gets a picture that is also its cover.
	const listed = await request.get('/api/v1/nodes', { params: { q: names.boxed } });
	const [boxed] = (await listed.json()) as { id: string }[];
	const media = await request.get(`/api/v1/nodes/${boxed.id}/media`);
	const [file] = (await media.json()) as { id: string }[];
	const set = await request.post(`/api/v1/media/${file.id}/attachments/cover`, {
		data: { target_type: 'node', target_id: boxed.id }
	});
	expect(set.status(), await set.text()).toBe(200);

	// Has a cover: only that item.
	await page.goto(`/items?f=${token([ofType, { kind: 'media', mode: 'has', cover: true }])}`);
	await expect(link(page, names.boxed).first()).toBeVisible();
	await expect(link(page, names.receipted)).toHaveCount(0);

	// Photos but no cover: the item with a file and no cover, not the covered one or the bare one.
	await page.goto(
		`/items?f=${token([ofType, { kind: 'media', mode: 'has' }, { kind: 'media', mode: 'none', cover: true }])}`
	);
	await expect(link(page, names.receipted).first()).toBeVisible();
	await expect(link(page, names.boxed)).toHaveCount(0);
	await expect(link(page, names.bare)).toHaveCount(0);
	await expect(page.getByRole('list', { name: 'Active filters' })).toContainText('Has no cover');

	// The row offers the choice and says which is picked.
	await page
		.getByRole('button', { name: /Filters/ })
		.first()
		.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByLabel('Condition 3, cover')).toHaveValue('cover');
	await dialog.getByLabel('Condition 3, cover').selectOption({ label: 'other than the cover' });
	await dialog.getByRole('button', { name: 'Done' }).click();
	// "Has media, and none other than the cover": the item whose only file is its cover.
	await expect(link(page, names.boxed).first()).toBeVisible();
	await expect(link(page, names.receipted)).toHaveCount(0);
});
