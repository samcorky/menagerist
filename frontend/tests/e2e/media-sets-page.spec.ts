import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext } from './fixtures';
import { uniqueName } from './helpers';

/** An item's media in the sets its type defines, and moving files between them (#1206). */
const typeIds: string[] = [];
const itemIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of typeIds.splice(0)) await request.delete(`/api/v1/node-types/${id}`);
});

const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

const media = (title: string, display: 'any' | 'images', cover: 'yes' | 'no') => ({
	type: 'null',
	title,
	'x-menagerist': { kind: 'media', display, cover }
});

/** An item of a type with two sets: pictures for the box, and receipts that are never the cover. */
async function setUp(request: APIRequestContext) {
	const label = uniqueName('Boxed');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/node-types', {
		data: {
			slug,
			label,
			attributes_schema: {
				type: 'object',
				properties: {
					box: media('Photos of the box', 'images', 'yes'),
					receipts: media('Receipt scans', 'any', 'no')
				},
				'x-menagerist': { layout: [{ key: 'box' }, { key: 'receipts' }] }
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	typeIds.push(((await made.json()) as { id: string }).id);
	const item = await request.post('/api/v1/nodes', { data: { name: 'Boxed item', type: slug } });
	expect(item.status(), await item.text()).toBe(201);
	const id = ((await item.json()) as { id: string }).id;
	itemIds.push(id);

	const attach = async (name: string, type: string, body: Buffer, fieldKey?: string) => {
		const res = await request.post('/api/v1/media/attachments', {
			multipart: {
				file: { name, mimeType: type, buffer: body },
				target_type: 'node',
				target_id: id,
				...(fieldKey ? { field_key: fieldKey } : {})
			}
		});
		expect(res.status(), await res.text()).toBeLessThan(300);
	};
	await attach('loose.jpg', 'image/jpeg', picture('cover-landscape.jpg'));
	await attach('front.jpg', 'image/jpeg', picture('cover-portrait.jpg'), 'box');
	await attach('till.jpg', 'image/jpeg', picture('cover-rotated.jpg'), 'receipts');
	await attach('receipt.txt', 'text/plain', Buffer.from('Receipt'), 'receipts');
	return { id };
}

const section = (page: import('./fixtures').Page, name: string) =>
	page.getByRole('region', { name, exact: true });

test('each set has its own section with its own files', async ({ page, request }) => {
	const { id } = await setUp(request);
	await page.goto(`/items/${id}`);

	await expect(section(page, 'Photos')).toBeVisible();
	await expect(section(page, 'Photos of the box')).toBeVisible();
	await expect(section(page, 'Receipt scans')).toBeVisible();
	await expect(section(page, 'Photos').getByText('loose.jpg')).toBeVisible();
	await expect(section(page, 'Photos of the box').getByText('front.jpg')).toBeVisible();
	await expect(section(page, 'Receipt scans').getByText('till.jpg')).toBeVisible();
	await expect(section(page, 'Receipt scans').getByText('receipt.txt')).toBeVisible();
	await expect(section(page, 'Photos of the box').getByText('loose.jpg')).toHaveCount(0);
	if (process.env.SHOTS_DIR) {
		await section(page, 'Photos of the box').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/sets-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await section(page, 'Photos of the box').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/sets-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('a picture is moved to another set from its menu', async ({ page, request }) => {
	const { id } = await setUp(request);
	await page.goto(`/items/${id}`);
	await section(page, 'Photos').waitFor();

	await page.getByRole('button', { name: 'More actions for loose.jpg' }).click();
	await page.getByRole('menuitem', { name: 'Move to Photos of the box' }).click();

	await expect(page.getByText('Moved to Photos of the box')).toBeVisible();
	await expect(section(page, 'Photos of the box').getByText('loose.jpg')).toBeVisible();
	await expect(section(page, 'Photos').getByText('loose.jpg')).toHaveCount(0);
	const listed = await request.get(`/api/v1/nodes/${id}/media`);
	const moved = ((await listed.json()) as { filename: string; field_key: string | null }[]).find(
		(m) => m.filename === 'loose.jpg'
	);
	expect(moved?.field_key).toBe('box');
});

test('a set that is never the cover does not offer it, and a file only goes where it fits', async ({
	page,
	request
}) => {
	const { id } = await setUp(request);
	await page.goto(`/items/${id}`);
	await section(page, 'Receipt scans').waitFor();

	// A picture in "Receipt scans" cannot be made the cover.
	await page.getByRole('button', { name: 'More actions for till.jpg' }).click();
	await expect(page.getByRole('menuitem', { name: 'Set as cover' })).toHaveCount(0);
	await page.keyboard.press('Escape');

	// The text file can go to the default set, but not to the pictures-only set.
	await page.getByRole('button', { name: 'More actions for receipt.txt' }).click();
	await expect(page.getByRole('menuitem', { name: 'Move to Photos of the box' })).toHaveCount(0);
	await expect(page.getByRole('menuitem', { name: 'Move to Photos', exact: true })).toBeVisible();
});

test('a file is added straight into a set, and a pictures-only set turns away other files', async ({
	page,
	request
}) => {
	const { id } = await setUp(request);
	await page.goto(`/items/${id}`);
	await section(page, 'Photos of the box').waitFor();

	const box = section(page, 'Photos of the box').locator('input[type="file"]');
	await box.setInputFiles({
		name: 'sleeve.jpg',
		mimeType: 'image/jpeg',
		buffer: picture('cover-landscape.jpg')
	});
	// The saved card has its menu; the preview shown while it uploads does not.
	await expect(page.getByRole('button', { name: 'More actions for sleeve.jpg' })).toBeVisible();
	await expect(section(page, 'Photos of the box').getByText('sleeve.jpg')).toBeVisible();

	await box.setInputFiles({
		name: 'notes.txt',
		mimeType: 'text/plain',
		buffer: Buffer.from('notes')
	});
	await expect(page.getByText('Photos of the box takes pictures only')).toBeVisible();
	await expect(page.getByText('notes.txt')).toHaveCount(0);

	const listed = await request.get(`/api/v1/nodes/${id}/media`);
	const sleeve = ((await listed.json()) as { filename: string; field_key: string | null }[]).find(
		(m) => m.filename === 'sleeve.jpg'
	);
	expect(sleeve?.field_key).toBe('box');
});

test('a set takes one kind of file and holds a set number of them', async ({ page, request }) => {
	const label = uniqueName('Limited');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/node-types', {
		data: {
			slug,
			label,
			attributes_schema: {
				type: 'object',
				properties: {
					notes: {
						type: 'null',
						title: 'Notes',
						'x-menagerist': { kind: 'media', display: 'documents', max: '2' }
					}
				}
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	typeIds.push(((await made.json()) as { id: string }).id);
	const item = await request.post('/api/v1/nodes', { data: { name: 'Limited item', type: slug } });
	const id = ((await item.json()) as { id: string }).id;
	itemIds.push(id);
	await page.goto(`/items/${id}`);
	const notes = section(page, 'Notes');
	await expect(notes.getByRole('heading', { name: /Notes\s*\(0 of 2\)/ })).toBeVisible();
	const input = notes.locator('input[type="file"]');

	// Only documents go in.
	await input.setInputFiles({
		name: 'sleeve.jpg',
		mimeType: 'image/jpeg',
		buffer: picture('cover-landscape.jpg')
	});
	await expect(page.getByText('Notes takes documents only')).toBeVisible();

	// Three at once: the room for two is used, and the rest are said to be left out.
	const text = (name: string) => ({
		name,
		mimeType: 'text/plain',
		buffer: Buffer.from(name)
	});
	await input.setInputFiles([text('a.txt'), text('b.txt'), text('c.txt')]);
	await expect(page.getByText('Notes holds up to 2')).toBeVisible();
	await expect(page.getByRole('button', { name: 'More actions for b.txt' })).toBeVisible();
	await expect(notes.getByRole('heading', { name: /Notes\s*\(2 of 2\)/ })).toBeVisible();
	await expect(page.getByText('c.txt')).toHaveCount(0);

	// A full set takes no more.
	await expect(input).toBeDisabled();
});

test('a file dropped anywhere on a set goes into it', async ({ page, request }) => {
	const { id } = await setUp(request);
	await page.goto(`/items/${id}`);
	const receipts = section(page, 'Receipt scans');
	await receipts.waitFor();

	const data = await page.evaluateHandle(() => {
		const transfer = new DataTransfer();
		transfer.items.add(new File(['dropped'], 'dropped.txt', { type: 'text/plain' }));
		return transfer;
	});
	// Dropped on the heading, away from the tile.
	await receipts.getByRole('heading').dispatchEvent('drop', { dataTransfer: data });

	await expect(page.getByRole('button', { name: 'More actions for dropped.txt' })).toBeVisible();
	await expect(receipts.getByText('dropped.txt')).toBeVisible();
	const listed = await request.get(`/api/v1/nodes/${id}/media`);
	const dropped = ((await listed.json()) as { filename: string; field_key: string | null }[]).find(
		(m) => m.filename === 'dropped.txt'
	);
	expect(dropped?.field_key).toBe('receipts');
});

test('the + beside a set name opens the file chooser for that set', async ({ page, request }) => {
	const { id } = await setUp(request);
	await page.goto(`/items/${id}`);
	await section(page, 'Receipt scans').waitFor();

	const chooser = page.waitForEvent('filechooser');
	await page.getByRole('button', { name: 'Add files to Receipt scans' }).click();
	await (
		await chooser
	).setFiles({ name: 'plus.txt', mimeType: 'text/plain', buffer: Buffer.from('plus') });

	await expect(page.getByRole('button', { name: 'More actions for plus.txt' })).toBeVisible();
	const listed = await request.get(`/api/v1/nodes/${id}/media`);
	const added = ((await listed.json()) as { filename: string; field_key: string | null }[]).find(
		(m) => m.filename === 'plus.txt'
	);
	expect(added?.field_key).toBe('receipts');
});
