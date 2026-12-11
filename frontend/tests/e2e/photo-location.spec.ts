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
