import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Connections filtered and sorted like items: by place, by a field's value, and by date (#1470). */
const { cleanUp } = ownedData();
const itemIds: string[] = [];
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

const row = (page: Page, text: string) => page.getByRole('row').filter({ hasText: text });

test('connections are filtered by a place and sorted by a field', async ({ page, request }) => {
	const label = uniqueName('Met at');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug,
			label,
			directional: false,
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location' }
					},
					years: { title: 'Years', type: 'number', 'x-menagerist': { kind: 'number' } }
				}
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);

	const suffix = uniqueName('x').replace(/\W+/g, '');
	const item = async (name: string) => {
		const res = await request.post('/api/v1/nodes', { data: { name } });
		expect(res.status(), await res.text()).toBe(201);
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const hub = await item(`Hub${suffix}`);
	const truro = `Truro${suffix}`;
	const london = `London${suffix}`;
	for (const [name, attributes] of [
		[truro, { spot: { lat: 50.2632, lon: -5.051 }, years: 2 }],
		[london, { spot: { lat: 51.5074, lon: -0.1278 }, years: 9 }]
	] as const) {
		const other = await item(name);
		const res = await request.post('/api/v1/edges', {
			data: { source_id: hub, target_id: other, type: slug, attributes }
		});
		expect(res.status(), await res.text()).toBe(201);
	}

	await page.goto(`/library/connections?q=${suffix}`);
	await expect(row(page, truro)).toHaveCount(1);
	await expect(row(page, london)).toHaveCount(1);

	// A place: only the connection near Truro remains.
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Condition 1, field' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${label} Spot`);
	await page.getByRole('option', { name: 'Spot', exact: true }).click();
	await expect(dialog.getByLabel('Condition 1, operator')).toHaveValue('near');
	await dialog.getByRole('button', { name: 'Condition 1, value, position, choose place' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose a place' });
	await picker.getByLabel('Position', { exact: true }).fill('50.266, -5.0527');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await expect(row(page, truro)).toHaveCount(1);
	await expect(row(page, london)).toHaveCount(0);
	await dialog.getByRole('button', { name: 'Done' }).click();

	// The link keeps the filter, and a chip says what it is.
	await page.reload();
	await expect(page.getByText(/Spot is within/)).toBeVisible();
	await expect(row(page, london)).toHaveCount(0);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/connections-filters-desktop.png` });
		await page.setViewportSize({ width: 390, height: 780 });
		await page.screenshot({ path: `${shots}/connections-filters-phone.png` });
		await page.setViewportSize({ width: 1280, height: 800 });
	}

	// Without the place, sorted by a field's value: the largest first.
	await page.getByRole('button', { name: /^Clear/ }).click();
	await page.getByRole('button', { name: /^Filters/ }).click();
	await dialog.getByRole('combobox', { name: 'Sort by' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${label} Years`);
	await page.getByRole('option', { name: 'Years', exact: true }).click();
	await dialog.getByLabel('Sort direction').selectOption({ label: 'Descending' });
	await dialog.getByRole('button', { name: 'Done' }).click();
	const ours = page.getByRole('row').filter({ hasText: suffix });
	await expect(ours.first()).toContainText(london);
	await expect(ours.nth(1)).toContainText(truro);
});
