import { readFileSync } from 'node:fs';
import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A photo that records where it was taken: the viewer says so and can remove it, and a person
 * can have it removed from everything they upload.
 */
test.describe.configure({ mode: 'serial' });

const { makeItem, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	await request.delete('/api/v1/me/settings/maps.remove_photo_location');
	await cleanUp(request);
});

const photo = readFileSync('tests/e2e/assets/photo-with-gps.jpg');

async function addPhoto(request: Parameters<typeof makeItem>[0], itemId: string): Promise<string> {
	const res = await request.post('/api/v1/media/attachments', {
		multipart: {
			target_type: 'node',
			target_id: itemId,
			file: { name: 'find.jpg', mimeType: 'image/jpeg', buffer: photo }
		}
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	return (await res.json()).asset_id;
}

/** Give an item a location field of its own, called Found at. */
async function addLocationField(request: Parameters<typeof makeItem>[0], itemId: string) {
	const fields = await request.patch(`/api/v1/nodes/${itemId}`, {
		headers: { 'Content-Type': 'application/merge-patch+json' },
		data: {
			extra_schema: {
				$schema: 'https://json-schema.org/draft/2020-12/schema',
				type: 'object',
				properties: {
					found: {
						title: 'Found at',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						required: ['lat', 'lon'],
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(fields.ok(), await fields.text()).toBeTruthy();
}

test('the viewer says where a photo was taken and removes it', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Coin'));
	const asset = await addPhoto(request, item.id);

	await page.goto(`/items/${item.id}`);
	await page
		.getByRole('button', { name: /find\.jpg/ })
		.first()
		.click();
	const details = page.getByTestId('viewer-details');
	await expect(details.getByText('51.507222, -0.1275')).toBeVisible();
	await expect(details.getByTestId('place-map').locator('.place-pin')).toBeVisible();

	await details.getByRole('button', { name: 'Remove location' }).click();
	await details.getByRole('button', { name: 'Remove for good' }).click();

	await expect(page.getByText('Location removed from the picture')).toBeVisible();
	await expect(details.getByText('51.507222, -0.1275')).toHaveCount(0);
	const after = await request.get(`/api/v1/media/${asset}/location`);
	expect(await after.json()).toEqual({ location: null });
});

test('an upload drops its location for someone who asked', async ({ request }) => {
	const res = await request.patch('/api/v1/me/settings', {
		data: { values: { 'maps.remove_photo_location': true } }
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	const item = await makeItem(request, uniqueName('Coin'));

	const asset = await addPhoto(request, item.id);

	const where = await request.get(`/api/v1/media/${asset}/location`);
	expect(await where.json()).toEqual({ location: null });
});

test('a photo offers where it was taken for an empty location field (#924)', async ({
	page,
	request
}) => {
	// Removed from the file, and still offered for the item.
	const set = await request.patch('/api/v1/me/settings', {
		data: { values: { 'maps.remove_photo_location': true } }
	});
	expect(set.ok(), await set.text()).toBeTruthy();
	const item = await makeItem(request, uniqueName('Coin'));
	await addLocationField(request, item.id);

	await page.goto(`/items/${item.id}`);
	await page
		.locator('input[type=file]')
		.first()
		.setInputFiles({ name: 'find.jpg', mimeType: 'image/jpeg', buffer: photo });
	await expect(page.getByRole('button', { name: 'Set Found at' })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		// Let the toast finish sliding in.
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${shots}/photo-place.png` });
	}
	await page.getByRole('button', { name: 'Set Found at' }).click();

	const stored = async () =>
		(await (await request.get(`/api/v1/nodes/${item.id}`)).json()).attributes.found;
	await expect.poll(stored).toMatchObject({ source: 'photo' });
	// The page reads the item again, so the field shows without a reload.
	await expect(page.getByTestId('item-main').getByText('51.507222, -0.1275')).toBeVisible();
});

test("the viewer sets the item's place from a photo it already has (#924)", async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Coin'));
	await addLocationField(request, item.id);
	await addPhoto(request, item.id);

	await page.goto(`/items/${item.id}`);
	await page
		.getByRole('button', { name: /find\.jpg/ })
		.first()
		.click();
	const details = page.getByTestId('viewer-details');
	await details.getByRole('button', { name: 'Set Found at' }).click();

	const stored = async () =>
		(await (await request.get(`/api/v1/nodes/${item.id}`)).json()).attributes.found;
	await expect.poll(stored).toMatchObject({ source: 'photo' });
	// Filled, so it is not offered again, and never written over.
	await expect(details.getByRole('button', { name: 'Set Found at' })).toHaveCount(0);
});

test('the gallery shows on a map where its pictures were taken', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Coin'));
	await addPhoto(request, item.id);
	const plain = await request.post('/api/v1/media/attachments', {
		multipart: {
			target_type: 'node',
			target_id: item.id,
			file: {
				name: 'plain.jpg',
				mimeType: 'image/jpeg',
				buffer: readFileSync('tests/e2e/assets/cover-landscape.jpg')
			}
		}
	});
	expect(plain.ok(), await plain.text()).toBeTruthy();

	await page.goto(`/items/${item.id}`);
	await page.getByTestId('media-toolbar').getByRole('button', { name: 'Map' }).click();

	const map = page.getByTestId('photo-map');
	await expect(map.getByRole('status')).toHaveText('1 of 2 pictures says where it was taken');
	await expect(map.locator('.place-pin')).toHaveCount(1);
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.waitForTimeout(800);
		await map.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/gallery-map.png` });
	}

	// The map may still be settling, so a first tap can miss the marker: tap until it opens.
	const details = page.getByTestId('viewer-details');
	await expect(async () => {
		if (!(await details.isVisible())) {
			await map.getByRole('button', { name: 'find.jpg' }).click({ timeout: 2000 });
		}
		await expect(details).toBeVisible({ timeout: 2000 });
	}).toPass();
});
