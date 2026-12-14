import { test, expect, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Finding items by place from the Filters panel. Conditions name this test's own item type. */

const { makeItemType, cleanUp } = ownedData();
const seededItemIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of seededItemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	await cleanUp(request);
});

const itemLink = (page: Page, name: string) => page.getByRole('link', { name: new RegExp(name) });

test('items are found near a place or the device, and by having none', async ({
	page,
	context,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Find'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const suffix = uniqueName('x').replace(/\W+/g, '');
	const names = { truro: `Truro${suffix}`, london: `London${suffix}`, lost: `Lost${suffix}` };
	for (const [name, attributes] of [
		[names.truro, { spot: { lat: 50.2632, lon: -5.051 } }],
		[names.london, { spot: { lat: 51.5074, lon: -0.1278 } }],
		[names.lost, {}]
	] as const) {
		const made = await request.post('/api/v1/nodes', {
			data: { name, type: type.slug, attributes }
		});
		expect(made.status(), await made.text()).toBe(201);
		seededItemIds.push(((await made.json()) as { id: string }).id);
	}

	await page.goto('/items');
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Condition 1, field' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${type.label} Spot`);
	await page.getByRole('option', { name: 'Spot', exact: true }).click();
	await expect(dialog.getByLabel('Condition 1, operator')).toHaveValue('near');

	const picker = page.getByRole('dialog', { name: 'Choose a place' });
	await dialog.getByRole('button', { name: 'Condition 1, value, position, choose place' }).click();
	await picker.getByLabel('Position', { exact: true }).fill('50.266, -5.0527');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await expect(itemLink(page, names.truro)).toBeVisible();
	await expect(itemLink(page, names.london)).toHaveCount(0);

	// The device's own position, asked for when the button is pressed.
	await context.grantPermissions(['geolocation']);
	await context.setGeolocation({ latitude: 51.5, longitude: -0.12 });
	await dialog.getByRole('button', { name: 'Near me' }).click();
	await expect(itemLink(page, names.london)).toBeVisible();
	await expect(itemLink(page, names.truro)).toHaveCount(0);

	await dialog.getByLabel('Condition 1, value, distance in km').fill('400');
	await expect(itemLink(page, names.truro)).toBeVisible();

	// The link keeps the search, and the chip says what it is.
	await dialog.getByRole('button', { name: 'Done' }).click();
	await page.reload();
	await expect(page.getByText(/Spot is within 400 km of 51\.5, -0\.12/)).toBeVisible();
	await expect(itemLink(page, names.london)).toBeVisible();
	await expect(itemLink(page, names.lost)).toHaveCount(0);

	await page.getByRole('button', { name: /^Filters/ }).click();
	await dialog.getByLabel('Condition 1, operator').selectOption({ label: 'is not set' });
	await expect(itemLink(page, names.lost)).toBeVisible();
	await expect(itemLink(page, names.london)).toHaveCount(0);
});

test('items are listed nearest first from a position', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Near'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const suffix = uniqueName('x').replace(/\W+/g, '');
	const names = { london: `London${suffix}`, truro: `Truro${suffix}` };
	for (const [name, spot] of [
		[names.london, { lat: 51.5074, lon: -0.1278 }],
		[names.truro, { lat: 50.2632, lon: -5.051 }]
	] as const) {
		const made = await request.post('/api/v1/nodes', {
			data: { name, type: type.slug, attributes: { spot } }
		});
		expect(made.status(), await made.text()).toBe(201);
		seededItemIds.push(((await made.json()) as { id: string }).id);
	}
	const ours = page.getByRole('link', { name: new RegExp(suffix) });

	await page.goto('/items');
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Sort by' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${type.label} Spot`);
	await page.getByRole('option', { name: 'Spot', exact: true }).click();
	await expect(dialog.getByText('Add a position to sort by distance.')).toBeVisible();

	await dialog.getByRole('button', { name: 'Sort from this position, choose place' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose a place' });
	await picker.getByLabel('Position', { exact: true }).fill('50.266, -5.0527');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await expect(ours.first()).toHaveText(new RegExp(names.truro));

	await dialog.getByLabel('Sort direction').selectOption({ label: 'Furthest first' });
	await expect(ours.first()).toHaveText(new RegExp(names.london));
});

test('a position can be chosen by looking a place up', async ({ page, request }) => {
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
	const type = await makeItemType(request, uniqueName('Look'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();

	await page.goto('/items');
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Condition 1, field' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${type.label} Spot`);
	await page.getByRole('option', { name: 'Spot', exact: true }).click();

	await dialog.getByRole('button', { name: 'Condition 1, value, position, choose place' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose a place' });
	const search = picker.getByLabel('Search or paste a position');
	await search.fill('truro');
	await search.press('Enter');
	await picker.getByRole('button', { name: 'Truro, Cornwall' }).click();
	await picker.getByRole('button', { name: 'Use this place' }).click();

	await expect(dialog.getByTestId('query-position')).toHaveText(
		'Truro, Cornwall (50.2632, -5.051)'
	);
});

test('filters by an area looked up by name, and keeps it (#1341)', async ({ page, request }) => {
	const name = uniqueName('Wood').replace(/\W+/g, '');
	const outline = [
		[
			[
				[-1.8, 50.7],
				[-1.3, 50.7],
				[-1.3, 51.0],
				[-1.8, 51.0],
				[-1.8, 50.7]
			]
		]
	];
	// The lookup service is stood in for, so the test asks nobody outside.
	await page.route('**/api/v1/system/map', async (route) => {
		const real = await route.fetch();
		await route.fulfill({ json: { ...(await real.json()), area_lookup: true } });
	});
	await page.route('**/api/v1/places/areas/search', (route) =>
		route.fulfill({ json: { areas: [{ label: name, outline }] } })
	);
	const type = await makeItemType(request, uniqueName('Look'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location' }
					}
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const place = async (label: string, lat: number, lon: number) => {
		const res = await request.post('/api/v1/nodes', {
			data: { name: `${name} ${label}`, type: type.slug, attributes: { spot: { lat, lon } } }
		});
		expect(res.status(), await res.text()).toBe(201);
		const created = (await res.json()) as { id: string; name: string };
		seededItemIds.push(created.id);
		return created;
	};
	const inside = await place('inside', 50.85, -1.6);
	const outside = await place('outside', 51.5, -0.1);

	await page.goto(`/items?q=${name}`);
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Condition 1, field' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${type.label} Spot`);
	await page.getByRole('option', { name: 'Spot', exact: true }).click();
	await dialog.getByLabel('Condition 1, operator').selectOption({ label: 'is in the area' });

	const find = dialog.getByLabel('Condition 1, value, find an area by name');
	await find.fill('wood');
	await find.press('Enter');
	await dialog.getByRole('button', { name, exact: true }).click();

	await expect(dialog.getByLabel('Condition 1, value, saved area')).not.toHaveValue('');
	await expect(page.getByRole('list', { name: 'Active filters' })).toContainText(
		`is in the area ${name}`
	);
	await expect(page.getByRole('link', { name: new RegExp(inside.name) })).toBeVisible();
	await expect(page.getByRole('link', { name: new RegExp(outside.name) })).toHaveCount(0);
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/area-search.png` });

	await dialog.getByRole('button', { name: `Delete the saved area ${name}` }).click();
	await page.getByRole('button', { name: 'Delete', exact: true }).click();
	await expect(dialog.getByLabel('Condition 1, value, saved area')).toHaveCount(0);
});
