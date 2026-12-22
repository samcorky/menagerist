import { readFile } from 'node:fs/promises';
import { test, expect } from './fixtures';
import { createItemType, uniqueName, chooseItemType } from './helpers';

/**
 * Input, validation and view coverage for the location field kind, driven through the real UI.
 * Split from field-types.spec.ts so the end-to-end shards stay balanced.
 */

test('location field: chosen from a pasted link, then saved and shown', async ({ page }) => {
	const typeLabel = uniqueName('Plaque');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Blue plaque'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const box = picker.getByLabel('Position', { exact: true });
	const use = picker.getByRole('button', { name: 'Use this place' });

	await box.fill('95, -0.14158751');
	await expect(picker.getByText('Latitude runs from -90 to 90')).toBeVisible();
	await expect(use).toBeDisabled();

	await box.fill('https://www.openstreetmap.org/?mlat=51.501009&mlon=-0.14158751');
	await picker.getByLabel('Place name (optional)').fill('Buckingham Palace');
	await use.click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Buckingham Palace', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('51.501009, -0.141588', { exact: true })).toBeVisible();
});

test('location field: filled from the device position when asked', async ({ page, context }) => {
	await context.grantPermissions(['geolocation']);
	await context.setGeolocation({ latitude: 50.2632, longitude: -5.051, accuracy: 12 });
	const typeLabel = uniqueName('Find');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Coin'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const box = picker.getByLabel('Position', { exact: true });
	const chosen = picker.getByTestId('chosen-position');
	await box.fill('///filled.count.soap');
	await expect(picker.getByText('what3words addresses cannot be read here')).toBeVisible();
	await box.fill('9C3XGV2Q+8X');
	await expect(chosen).toHaveText(/^51\.50\d+, -0\.1\d+$/);
	await picker.getByRole('button', { name: 'Use my position' }).click();
	await expect(chosen).toHaveText('50.2632, -5.051');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('50.2632, -5.051', { exact: true })).toBeVisible();
});

test('location field: filled by looking the place up', async ({ page }) => {
	// The lookup service is stood in for, so the test asks nobody outside.
	await page.route('**/api/v1/system/map', async (route) => {
		const real = await route.fetch();
		await route.fulfill({ json: { ...(await real.json()), address_lookup: true } });
	});
	await page.route('**/api/v1/places/search', (route) =>
		route.fulfill({
			json: { places: [{ lat: 50.2632, lon: -5.051, label: 'Truro, Cornwall' }] }
		})
	);
	const typeLabel = uniqueName('Look');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Token'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const box = picker.getByLabel('Search or paste a position');
	await box.fill('truro');
	await box.press('Enter');
	await picker.getByRole('button', { name: 'Truro, Cornwall' }).click();
	await expect(picker.getByTestId('chosen-position')).toHaveText('50.2632, -5.051');
	await expect(picker.getByLabel('Place name (optional)')).toHaveValue('Truro, Cornwall');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();

	await expect(page.getByText('50.2632, -5.051', { exact: true })).toBeVisible();
	await expect(page.getByText('Truro, Cornwall')).toBeVisible();
});

test('location field: a pin is put on a map, moved by keyboard, and shown', async ({ page }) => {
	const typeLabel = uniqueName('Spot');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});
	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Fossil'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const map = page.getByTestId('place-map');
	// A drawn tile shows the page's security policy lets the tile host in.
	await expect(map.locator('.leaflet-tile-loaded').first()).toBeVisible();
	await map.click({ position: { x: 200, y: 100 } });
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const chosen = picker.getByTestId('chosen-position');
	await expect(chosen).toHaveText(/^-?\d+(\.\d+)?, -?\d+(\.\d+)?$/);

	const before = await chosen.innerText();
	await map.getByTitle('Pin: drag it, or use the arrow keys').press('ArrowRight');
	await expect(chosen).not.toHaveText(before);

	await picker.getByLabel('Position', { exact: true }).fill('50.2632, -5.051');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(map.locator('.place-pin')).toBeVisible();
	await expect(map.getByText('© OpenStreetMap contributors')).toBeVisible();
});

test('location field: the map can wait behind a button', async ({ page, request }) => {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Pinned'),
			slug: `pinned-${Date.now()}`,
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location', map: 'button' }
					}
				}
			}
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Pin'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: { spot: { lat: 50.2632, lon: -5.051, label: 'Truro' } }
		}
	});
	expect(made.status(), await made.text()).toBe(201);

	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	await expect(page.getByTestId('place-map')).toHaveCount(0);
	await page.getByRole('button', { name: 'Show map' }).click();
	const popup = page.getByRole('dialog', { name: 'Truro' });
	await expect(popup.getByTestId('place-map').locator('.place-pin')).toBeVisible();
});

test('location field: a reduced precision shows a rounded place and no name', async ({
	page,
	request
}) => {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Hidden'),
			slug: `hidden-${Date.now()}`,
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location', precision: '1km', map: 'button' }
					}
				}
			}
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Stash'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: { spot: { lat: 50.263201, lon: -5.051034, label: '12 Quay Street' } }
		}
	});
	expect(made.status(), await made.text()).toBe(201);

	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	await expect(page.getByText('50.26, -5.05')).toBeVisible();
	await expect(page.getByText('Quay Street')).toHaveCount(0);
	await expect(page.getByText('50.263201')).toHaveCount(0);

	// The downloaded file holds the rounded place too, and says so before it is saved.
	await page.getByRole('button', { name: 'Export', exact: true }).click();
	const ask = page.getByRole('dialog', { name: 'Download with rounded places?' });
	await expect(ask).toBeVisible();
	const saving = page.waitForEvent('download');
	await ask.getByRole('button', { name: 'Download' }).click();
	const file = JSON.parse(await readFile(await (await saving).path(), 'utf8')) as {
		items: { attributes: unknown }[];
	};
	expect(file.items.map((item) => item.attributes)).toEqual([{ spot: { lat: 50.26, lon: -5.05 } }]);
});

test('location field: a table cell opens its map on request', async ({ page, request }) => {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Touring'),
			slug: `touring-${Date.now()}`,
			attributes_schema: {
				type: 'object',
				properties: {
					stops: {
						title: 'Stops',
						type: 'array',
						items: {
							type: 'object',
							properties: {
								at: {
									title: 'At',
									type: 'object',
									properties: { lat: { type: 'number' }, lon: { type: 'number' } },
									'x-menagerist': { kind: 'location' }
								}
							}
						},
						'x-menagerist': { kind: 'group' }
					}
				}
			}
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Tour'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: { stops: [{ at: { lat: 50.2632, lon: -5.051, label: 'Truro' } }] }
		}
	});
	expect(made.status(), await made.text()).toBe(201);

	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	const cell = page.getByRole('cell').filter({ hasText: 'Truro' });
	await expect(cell.getByRole('link', { name: 'Open in maps' })).toBeVisible();
	await cell.getByRole('button', { name: 'Show map' }).click();
	const popup = page.getByRole('dialog', { name: 'Truro' });
	await expect(popup.getByTestId('place-map').locator('.place-pin')).toBeVisible();
});

test('location field: opens in the map the person chose, and copies', async ({
	page,
	context,
	request
}) => {
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	const typeLabel = uniqueName('Shop');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Address', kind: 'location' }]
	});
	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Records'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Address' }).click();
	await page.getByLabel('Position', { exact: true }).fill('51.5074, -0.1278');
	await page.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);
	const item = page.url();

	const open = page.getByRole('link', { name: 'Open in maps' });
	await expect(open).toHaveAttribute('href', /openstreetmap\.org\/\?mlat=51\.5074&mlon=-0\.1278/);
	await page.getByRole('button', { name: 'Copy', exact: true }).click();
	await expect(page.getByText('Position copied')).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('51.5074, -0.1278');

	const set = async (value: string) => {
		const res = await request.patch('/api/v1/me/settings', {
			data: { values: { 'maps.map_app': value } }
		});
		expect(res.ok(), await res.text()).toBeTruthy();
	};
	await set('google');
	try {
		await page.goto(item);
		await expect(open).toHaveAttribute('href', /google\.com\/maps\/search.*51\.5074,-0\.1278/);
	} finally {
		await set('openstreetmap');
	}
});
