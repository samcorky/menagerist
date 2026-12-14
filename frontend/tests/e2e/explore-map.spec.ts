import type { APIRequestContext } from '@playwright/test';
import { test, expect } from './fixtures';

test('explore: places show on a map, and one opens its item', async ({ page, request }) => {
	// A word only these items hold, so other tests' places stay off the map.
	const word = `mapped${Date.now()}`;
	for (const [name, attributes] of [
		['Plaque', { spot: { lat: 50.2632, lon: -5.051 } }],
		['Post box', { spot: { lat: 57.4778, lon: -4.2247 } }],
		['Postcard', {}]
	] as const) {
		const made = await request.post('/api/v1/nodes', {
			data: {
				name: `${name} ${word}`,
				attributes,
				extra_schema: {
					type: 'object',
					properties: {
						spot: { type: 'object', title: 'Found at', 'x-menagerist': { kind: 'location' } }
					}
				}
			}
		});
		expect(made.status(), await made.text()).toBe(201);
	}

	await page.goto('/explore');
	await page.getByRole('link', { name: 'Map' }).filter({ hasText: 'where your items are' }).click();
	await page.getByRole('searchbox', { name: 'Search your items' }).fill(word);
	// The map is still on the whole world or wherever it opened: bring the matches into view.
	const count = page.getByRole('status').filter({ hasText: 'in view' });
	await expect(count).toContainText('1 item has no place');

	const map = page.getByTestId('cluster-map');
	await page.goto(`/explore/map?q=${word}`);
	await expect(count).toHaveText('2 places in view · 1 item has no place');
	await expect(map.locator('.place-pin')).toHaveCount(2);

	await map.getByRole('button', { name: `Plaque ${word}` }).click();
	const card = page.getByRole('dialog', { name: 'At this place' });
	// The card says which field put the item here.
	await expect(card).toContainText('Found at');
	await expect(card).toContainText('50.2632, -5.051');
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/map-card.png` });
	await card.getByRole('link', { name: `Plaque ${word}` }).click();
	await expect(page).toHaveURL(/\/items\//);
	await expect(page.getByText(`Plaque ${word}`)).toBeVisible();

	// Back finds the map as it was left.
	await page.goBack();
	await expect(map.locator('.place-pin')).toHaveCount(2);
});

test('explore: places at one spot are counted, and listed when tapped', async ({
	page,
	request
}) => {
	const word = `stacked${Date.now()}`;
	for (const name of ['First', 'Second']) {
		const made = await request.post('/api/v1/nodes', {
			data: { name: `${name} ${word}`, attributes: { spot: { lat: 51.5074, lon: -0.1278 } } }
		});
		expect(made.status(), await made.text()).toBe(201);
	}

	await page.goto(`/explore/map?q=${word}`);
	await page.getByTestId('cluster-map').getByRole('button', { name: '2 places' }).click();
	const card = page.getByRole('dialog', { name: 'At this place' });
	await expect(card.getByRole('link')).toHaveCount(2);

	await page.keyboard.press('Escape');
	await expect(card).toHaveCount(0);
});

test('explore: says when a search has no places, rather than none here', async ({ page }) => {
	await page.goto(`/explore/map?q=nowhere${Date.now()}`);
	await expect(page.getByText('Nothing that matches has a place')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Show all' })).toHaveCount(0);
});

/** Two places and an item without one, all named after `word`. */
async function placed(request: APIRequestContext, word: string): Promise<string[]> {
	const ids: string[] = [];
	for (const [name, attributes] of [
		['Plaque', { spot: { lat: 50.2632, lon: -5.051 } }],
		['Post box', { spot: { lat: 57.4778, lon: -4.2247 } }],
		['Postcard', {}]
	] as const) {
		const made = await request.post('/api/v1/nodes', {
			data: { name: `${name} ${word}`, attributes }
		});
		expect(made.status(), await made.text()).toBe(201);
		ids.push((await made.json()).id);
	}
	return ids;
}

test('items: the map view shows what the search finds, and is remembered (#921)', async ({
	page,
	request
}) => {
	const word = `browsed${Date.now()}`;
	await placed(request, word);

	await page.goto(`/items?q=${word}`);
	await page.getByRole('button', { name: 'Map view' }).click();

	const map = page.getByTestId('cluster-map');
	await expect(map.locator('.place-pin')).toHaveCount(2);
	const count = page.getByRole('status').filter({ hasText: 'in view' });
	await expect(count).toHaveText('2 places in view · 1 item has no place');
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/items-map.png` });
	// Nothing to sort or tick on a map.
	await expect(page.getByLabel('Sort by')).toHaveCount(0);

	await page.reload();
	await expect(page.getByRole('button', { name: 'Map view' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await expect(map.locator('.place-pin')).toHaveCount(2);

	await page.getByRole('button', { name: 'List view' }).click();
	await expect(map).toHaveCount(0);
	await expect(page.getByLabel('Sort by')).toBeVisible();
});

test('collections: the map view shows only what the collection holds (#921)', async ({
	page,
	request
}) => {
	const word = `held${Date.now()}`;
	const [plaque, , postcard] = await placed(request, word);
	const made = await request.post('/api/v1/collections', { data: { name: `Trip ${word}` } });
	expect(made.status(), await made.text()).toBe(201);
	const collection = await made.json();
	const added = await request.put(`/api/v1/collections/${collection.id}/items`, {
		data: { item_ids: [plaque, postcard] }
	});
	expect(added.ok(), await added.text()).toBe(true);

	await page.goto(`/collections/${collection.id}`);
	await page.getByRole('button', { name: 'Map view' }).click();

	await expect(page.getByTestId('cluster-map').locator('.place-pin')).toHaveCount(1);
	await expect(page.getByRole('status').filter({ hasText: 'in view' })).toHaveText(
		'1 place in view · 1 item has no place'
	);
});

test('explore: an area searched inside is outlined on the map (#1341)', async ({
	page,
	request
}) => {
	const word = `walled${Date.now()}`;
	const made = await request.post('/api/v1/places/areas', {
		data: {
			name: `Cornwall ${word}`,
			outline: [
				[
					[
						[-5.8, 50],
						[-4.2, 50],
						[-4.2, 50.8],
						[-5.8, 50.8],
						[-5.8, 50]
					]
				]
			]
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const area = (await made.json()) as { id: string };
	// One inside the area and one far from it.
	for (const [name, lat, lon] of [
		['Plaque', 50.2632, -5.051],
		['Post box', 57.4778, -4.2247]
	] as const) {
		const item = await request.post('/api/v1/nodes', {
			data: {
				name: `${name} ${word}`,
				attributes: { spot: { lat, lon } },
				extra_schema: {
					type: 'object',
					properties: {
						spot: { type: 'object', title: 'Found at', 'x-menagerist': { kind: 'location' } }
					}
				}
			}
		});
		expect(item.status(), await item.text()).toBe(201);
	}
	const query = {
		v: 1,
		where: {
			op: 'and',
			children: [
				{
					kind: 'field',
					field_kind: 'location',
					key: 'spot',
					op: 'in_area',
					value: { area: area.id }
				}
			]
		}
	};
	const f = Buffer.from(JSON.stringify(query)).toString('base64url');

	await page.goto(`/explore/map?q=${word}&f=${f}`);

	const map = page.getByTestId('cluster-map');
	await expect(map.locator('path.place-area')).toHaveCount(1);
	await expect(page.getByRole('status').filter({ hasText: 'in view' })).toContainText(
		`outline of Cornwall ${word}`
	);
	await expect(map.locator('.place-pin')).toHaveCount(1);
	await expect(map.getByRole('button', { name: `Plaque ${word}` })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/map-area.png` });
	await request.delete(`/api/v1/places/areas/${area.id}`);
});

test('items: an area is drawn on a map and searched inside (#1341)', async ({ page, request }) => {
	const word = `drawn${Date.now()}`;
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: `Plaque ${word}`,
			attributes: { spot: { lat: 50.2632, lon: -5.051 } },
			extra_schema: {
				type: 'object',
				properties: {
					spot: { type: 'object', title: 'Found at', 'x-menagerist': { kind: 'location' } }
				}
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	// A search naming an area that is gone, so that its input is on screen.
	const query = {
		v: 1,
		where: {
			op: 'and',
			children: [
				{
					kind: 'field',
					field_kind: 'location',
					key: 'spot',
					op: 'in_area',
					value: { area: '00000000-0000-7000-8000-000000000000' }
				}
			]
		}
	};
	const f = Buffer.from(JSON.stringify(query)).toString('base64url');
	await page.goto(`/items?q=${word}&f=${f}`);
	await page.getByRole('button', { name: /^Filters/ }).click();
	await page.getByRole('button', { name: 'Draw an area' }).click();

	const dialog = page.getByRole('dialog', { name: 'Draw an area' });
	const save = dialog.getByRole('button', { name: 'Save area' });
	await dialog.getByLabel('Name').fill(`Field ${word}`);
	const map = dialog.getByTestId('area-map');
	await expect(map.locator('.leaflet-control-scale')).toBeVisible();
	const box = (await map.boundingBox())!;
	// Three corners round the middle of the map.
	for (const [x, y] of [
		[0.3, 0.3],
		[0.7, 0.3],
		[0.5, 0.7]
	]) {
		await expect(save).toBeDisabled();
		await map.click({ position: { x: box.width * x, y: box.height * y } });
	}
	await expect(map.locator('.area-corner')).toHaveCount(3);
	await expect(map.locator('path.place-area')).toHaveCount(1);
	// A corner is taken away from the keyboard, and put back.
	await map.locator('.area-corner').first().press('Delete');
	await expect(map.locator('.area-corner')).toHaveCount(2);
	await map.click({ position: { x: box.width * 0.3, y: box.height * 0.3 } });
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/area-draw.png` });
	await save.click();

	await expect(dialog).toHaveCount(0);
	await expect(page.getByRole('combobox', { name: /saved area/ })).toContainText(`Field ${word}`);
	const areas = (await (await request.get('/api/v1/places/areas')).json()) as {
		id: string;
		name: string;
	}[];
	const saved = areas.find((area) => area.name === `Field ${word}`);
	expect(saved).toBeTruthy();

	// An outline can come from a file instead, taking the name it gives.
	await page.getByRole('button', { name: 'Draw an area' }).click();
	const paddock = {
		name: 'paddock.geojson',
		mimeType: 'application/geo+json',
		buffer: Buffer.from(
			JSON.stringify({
				type: 'Feature',
				properties: { name: `Imported ${word}` },
				// Two parts that overlap where the plaque is, the second with a hole.
				geometry: {
					type: 'MultiPolygon',
					coordinates: [
						[
							[
								[-5.8, 50],
								[-4.8, 50],
								[-4.8, 50.6],
								[-5.8, 50.6]
							]
						],
						[
							[
								[-5.3, 50.2],
								[-4.2, 50.2],
								[-4.2, 50.8],
								[-5.3, 50.8]
							],
							[
								[-4.7, 50.4],
								[-4.4, 50.4],
								[-4.4, 50.65],
								[-4.7, 50.65]
							]
						]
					]
				}
			})
		)
	};
	await page.getByTestId('area-file').setInputFiles(paddock);
	await expect(dialog.getByLabel('Name')).toHaveValue(`Imported ${word}`);
	await expect(map.locator('path.place-area')).toHaveCount(2);
	await expect(map.locator('.area-corner')).toHaveCount(0);
	if (shots) await page.screenshot({ path: `${shots}/area-parts.png` });
	await save.click();
	await expect(dialog).toHaveCount(0);
	await expect(page.getByRole('combobox', { name: /saved area/ })).toContainText(
		`Imported ${word}`
	);
	// A saved area can be called something else, and the search still uses it.
	await page.getByRole('button', { name: `Rename the saved area Imported ${word}` }).click();
	const renaming = page.getByRole('dialog', { name: 'Rename area' });
	await renaming.getByLabel('Name').fill(`Paddock ${word}`);
	await renaming.getByRole('button', { name: 'Rename' }).click();
	await expect(renaming).toHaveCount(0);
	await expect(page.getByRole('combobox', { name: /saved area/ })).toContainText(`Paddock ${word}`);
	// The item inside it is found.
	await page.keyboard.press('Escape');
	await expect(page.getByRole('link', { name: `Plaque ${word}` }).first()).toBeVisible();

	// On a phone the dialog is a sheet, and every button in it can be reached.
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto(`/items?q=${word}&f=${f}`);
	await page.getByRole('button', { name: /^Filters/ }).click();
	await page.getByRole('button', { name: 'Draw an area' }).click();
	await dialog.getByLabel('Name').fill('Back paddock');
	await expect(map.locator('.leaflet-control-scale')).toBeVisible();
	const narrow = (await map.boundingBox())!;
	for (const [x, y] of [
		[0.25, 0.3],
		[0.75, 0.4],
		[0.45, 0.75]
	]) {
		await map.click({ position: { x: narrow.width * x, y: narrow.height * y } });
	}
	await expect(save).toBeInViewport();
	await expect(save).toBeEnabled();
	if (shots) await page.screenshot({ path: `${shots}/area-draw-phone.png` });
	await request.delete(`/api/v1/places/areas/${saved!.id}`);
});
