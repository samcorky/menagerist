import { readFileSync } from 'node:fs';
import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeItem, cleanUp } = ownedData();

/** Files kept on a connection, such as a receipt from a seller (#1455). */
const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

test('a file can be added to a connection, kept after a reload and removed', async ({
	page,
	request
}) => {
	const label = uniqueName('Bought from');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			reverse_label: 'Sold to',
			directional: true
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	const poster = await makeItem(request, uniqueName('Poster'));
	const shop = await makeItem(request, uniqueName('Corner shop'));
	const edge = await request.post('/api/v1/edges', {
		data: { source_id: poster.id, target_id: shop.id, type: edgeType.slug }
	});
	expect(edge.status(), await edge.text()).toBe(201);
	const edgeId = ((await edge.json()) as { id: string }).id;

	await page.goto(`/items/${poster.id}`);
	// A connection type with no fields can still be opened, to keep files on it.
	await page.getByRole('button', { name: /^Edit connection to/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit connection' });
	const files = dialog.getByRole('region', { name: 'Files on this connection' });
	await expect(files.getByText('No files attached yet.')).toBeVisible();

	await files.locator('input[type="file"]').setInputFiles({
		name: 'receipt.jpg',
		mimeType: 'image/jpeg',
		buffer: picture('cover-landscape.jpg')
	});
	await expect(page.getByRole('button', { name: 'More actions for receipt.jpg' })).toBeVisible();
	// A connection's file is plain: it is never made a cover.
	await page.getByRole('button', { name: 'More actions for receipt.jpg' }).click();
	await expect(page.getByRole('menuitem', { name: /cover/i })).toHaveCount(0);
	await page.keyboard.press('Escape');

	const listed = await request.get(`/api/v1/edges/${edgeId}/media`);
	expect(
		((await listed.json()) as { attribute_key: string | null }[]).map((m) => m.attribute_key)
	).toEqual([null]);
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/connection-files.png` });
	await page.setViewportSize({ width: 390, height: 800 });
	if (shots) await page.screenshot({ path: `${shots}/connection-files-phone.png` });
	await page.setViewportSize({ width: 1280, height: 720 });

	// It is still there after a reload, and it is not the item's.
	await page.reload();
	await page.getByRole('button', { name: /^Edit connection to/ }).click();
	await expect(
		page
			.getByRole('dialog', { name: 'Edit connection' })
			.getByRole('button', { name: 'More actions for receipt.jpg' })
	).toBeVisible();
	const onItem = await request.get(`/api/v1/nodes/${poster.id}/media`);
	expect(await onItem.json()).toEqual([]);

	await request.delete(`/api/v1/edges/${edgeId}`);
	await request.delete(`/api/v1/edge-types/${edgeType.id}`);
});

test('a photo on a connection can set where the connection happened', async ({ page, request }) => {
	const label = uniqueName('Met at');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			reverse_label: 'Hosted',
			directional: true,
			attributes_schema: {
				$schema: 'https://json-schema.org/draft/2020-12/schema',
				type: 'object',
				properties: {
					where: {
						title: 'Where',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						required: ['lat', 'lon'],
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	const guest = await makeItem(request, uniqueName('Guest'));
	const host = await makeItem(request, uniqueName('Host'));
	const edge = await request.post('/api/v1/edges', {
		data: { source_id: guest.id, target_id: host.id, type: edgeType.slug }
	});
	expect(edge.status(), await edge.text()).toBe(201);
	const edgeId = ((await edge.json()) as { id: string }).id;
	const upload = await request.post('/api/v1/media/attachments', {
		multipart: {
			target_type: 'edge',
			target_id: edgeId,
			file: {
				name: 'party.jpg',
				mimeType: 'image/jpeg',
				buffer: readFileSync(new URL('./assets/photo-with-gps.jpg', import.meta.url))
			}
		}
	});
	expect(upload.ok(), await upload.text()).toBeTruthy();

	await page.goto(`/items/${guest.id}`);
	await page.getByRole('button', { name: /^Edit connection to/ }).click();
	await page
		.getByRole('dialog', { name: 'Edit connection' })
		.getByRole('button', { name: /party\.jpg/ })
		.first()
		.click();
	const details = page.getByTestId('viewer-details');
	await expect(details.getByText('51.507222, -0.1275')).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/connection-place.png` });
	await page.setViewportSize({ width: 390, height: 800 });
	if (shots) await page.screenshot({ path: `${shots}/connection-place-phone.png` });
	await page.setViewportSize({ width: 1280, height: 720 });
	await details.getByRole('button', { name: 'Set Where' }).click();
	await expect(page.getByText('Where set from the photo')).toBeVisible();

	const saved = await request.get(`/api/v1/edges/${edgeId}`);
	expect(
		((await saved.json()) as { attributes: Record<string, unknown> }).attributes.where
	).toEqual({ lat: 51.507222, lon: -0.1275, source: 'photo' });
	// Having a place, it is not offered again.
	await expect(details.getByRole('button', { name: 'Set Where' })).toHaveCount(0);

	await request.delete(`/api/v1/edges/${edgeId}`);
	await request.delete(`/api/v1/edge-types/${edgeType.id}`);
});

test.afterEach(async ({ request }) => {
	await cleanUp(request);
});
