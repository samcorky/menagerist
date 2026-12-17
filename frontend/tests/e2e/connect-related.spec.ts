import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * What a source links to an item's record, such as its cast, offered to be connected to the item
 * (#368). The source is answered by mocks; the items, the connection type and the connections are
 * real.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

const link = {
	external_id: '438631',
	kind: 'movie',
	fetched_at: '2026-12-05T12:00:00Z',
	applied_at: null
};

/** Other connection types may fit these items too: when the person can choose, pick this one. */
async function chooseWay(dialog: import('@playwright/test').Locator, slug: string) {
	await dialog.getByRole('heading', { name: 'Cast' }).waitFor();
	const choice = dialog.getByLabel('How Cast connect');
	if ((await choice.count()) > 0) await choice.selectOption(slug);
}

async function setUp(
	page: import('./fixtures').Page,
	request: import('@playwright/test').APIRequestContext,
	withPart = false,
	showPart = false,
	withNote = false
) {
	const filmType = await makeItemType(request, uniqueName('Film'));
	const personType = await makeItemType(request, uniqueName('Person'));
	const film = await makeItem(request, 'Dune', filmType.slug);
	const zendaya = await makeItem(request, 'Zendaya', personType.slug);
	const slug = uniqueName('Stars')
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug,
			label: 'Stars',
			reverse_label: 'Stars in',
			directional: true,
			source_types: [filmType.slug],
			target_types: [personType.slug],
			attributes_schema: withPart
				? {
						type: 'object',
						properties: {
							part: { type: 'string', title: 'Part played', 'x-menagerist': { kind: 'text' } },
							...(withNote && {
								note: { type: 'string', title: 'Note', 'x-menagerist': { kind: 'text' } }
							})
						},
						'x-menagerist': showPart ? { highlights: { connection: [{ key: 'part' }] } } : undefined
					}
				: undefined
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);

	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					link,
					attribution: null,
					website: null,
					gave: [],
					search_hint: null
				}
			]
		})
	);
	const person = (id: string, title: string, role: string, items: string[]) => ({
		external_id: id,
		title,
		details: [role],
		link_detail: role,
		image_url: null,
		url: null,
		item_ids: items,
		edition_item_ids: []
	});
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({
			json: {
				provider: 'tmdb',
				provider_label: 'TMDB',
				kind: 'movie',
				kind_label: 'Films',
				record: person('438631', 'Dune', '2021', [film.id]),
				summary: null,
				type_ids: [filmType.id],
				pictures: [],
				groups: [
					{
						key: 'cast',
						label: 'Cast',
						kind: 'person',
						kind_label: 'People',
						type_ids: [personType.id],
						records: [
							person('1', 'Zendaya', 'Chani', [zendaya.id]),
							person('2', 'Timothée Chalamet', 'Paul Atreides', [])
						]
					}
				]
			}
		})
	);
	return { film, zendaya, slug, personType };
}

test('the people a source links are connected, and the ones not yours are left alone', async ({
	page,
	request
}) => {
	const { film, zendaya, slug } = await setUp(page, request);
	await page.goto(`/items/${film.id}`);

	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	const dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await expect(dialog.getByRole('checkbox', { name: 'Connect Zendaya' })).toBeChecked();
	await expect(
		dialog.getByRole('checkbox', { name: 'Create and connect Timothée Chalamet' })
	).not.toBeChecked();
	await chooseWay(dialog, slug);
	await expect(dialog.getByRole('button', { name: 'Connect (1)' })).toBeEnabled();
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/related-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/related-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await dialog.getByRole('button', { name: 'Connect (1)' }).click();

	await expect(page.getByText('Connected 1 record')).toBeVisible();
	const edges = await request.get('/api/v1/edges', { params: { node_id: film.id } });
	expect((await edges.json()) as unknown[]).toEqual([
		expect.objectContaining({ source_id: film.id, target_id: zendaya.id, type: slug })
	]);
});

test('ticking one that is not yours creates it, matched to its record, and connects it', async ({
	page,
	request
}) => {
	const { film, slug } = await setUp(page, request);
	await page.route('**/api/v1/enrichment/items/*/links/tmdb', (route) =>
		route.fulfill({
			json: {
				external_id: '2',
				kind: 'person',
				fetched_at: '2026-12-05T12:00:00Z',
				applied_at: null
			}
		})
	);
	await page.goto(`/items/${film.id}`);

	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	const dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await chooseWay(dialog, slug);
	await dialog.getByRole('checkbox', { name: 'Create and connect Timothée Chalamet' }).click();
	await dialog.getByRole('button', { name: 'Connect (2)' }).click();

	await expect(page.getByText('Created 1 record and connected 2 records')).toBeVisible();
	const made = await request.get('/api/v1/nodes', { params: { q: 'Timothée Chalamet' } });
	const [created] = (await made.json()) as { id: string }[];
	expect(created).toBeDefined();
	const edges = await request.get('/api/v1/edges', { params: { node_id: film.id } });
	const found = (await edges.json()) as { target_id: string; type: string }[];
	expect(found.map((edge) => edge.target_id)).toContain(created.id);
	expect(found.every((edge) => edge.type === slug)).toBe(true);
	await request.delete(`/api/v1/nodes/${created.id}`);
});

test('what the source says about each link is kept in a field of the connection', async ({
	page,
	request
}) => {
	const { film, zendaya, slug } = await setUp(page, request, true);
	await page.goto(`/items/${film.id}`);

	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	const dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await chooseWay(dialog, slug);
	await expect(dialog.getByText('Part played')).toBeVisible();
	await expect(dialog.getByLabel('Keep what the source says about each in')).toBeChecked();
	await expect(dialog.getByText('only shows it once the connection type highlights')).toBeVisible();
	await dialog.getByRole('button', { name: 'Connect (1)' }).click();

	await expect(page.getByText('Connected 1 record')).toBeVisible();
	const edges = await request.get('/api/v1/edges', { params: { node_id: film.id } });
	expect((await edges.json()) as unknown[]).toEqual([
		expect.objectContaining({
			target_id: zendaya.id,
			type: slug,
			attributes: { part: 'Chani' }
		})
	]);
});

test('the field chosen for a source is remembered on the connection type', async ({
	page,
	request
}) => {
	const { film, slug } = await setUp(page, request, true, false, true);
	await page.goto(`/items/${film.id}`);
	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	let dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await chooseWay(dialog, slug);
	// Two text fields and nothing chosen: the person is asked.
	const field = dialog.getByLabel('Field for what the source says about Cast');
	await expect(field).toHaveValue('');
	await field.selectOption('part');
	await dialog.getByRole('button', { name: 'Connect (1)' }).click();
	await expect(page.getByText('Connected 1 record')).toBeVisible();

	const types = await request.get('/api/v1/edge-types');
	const saved = ((await types.json()) as { slug: string; attributes_schema: object }[]).find(
		(type) => type.slug === slug
	);
	expect(saved?.attributes_schema).toMatchObject({
		'x-menagerist': { detail_fields: { tmdb: 'part' } }
	});

	// Next time the field is already chosen.
	await page.reload();
	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await chooseWay(dialog, slug);
	await expect(dialog.getByLabel('Field for what the source says about Cast')).toHaveValue('part');
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/detail-field-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/detail-field-phone.png` });
	}
});

test('the detail is left off when its tick is cleared', async ({ page, request }) => {
	const { film, slug } = await setUp(page, request, true);
	await page.goto(`/items/${film.id}`);

	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	const dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await chooseWay(dialog, slug);
	await dialog.getByLabel('Keep what the source says about each in').click();
	await dialog.getByRole('button', { name: 'Connect (1)' }).click();

	await expect(page.getByText('Connected 1 record')).toBeVisible();
	const edges = await request.get('/api/v1/edges', { params: { node_id: film.id } });
	expect(((await edges.json()) as { attributes: object }[])[0].attributes).toEqual({});
});

test('a kept detail shows on the connection when its type highlights the field', async ({
	page,
	request
}) => {
	const { film, zendaya, slug } = await setUp(page, request, true, true);
	await page.goto(`/items/${film.id}`);

	await page.getByRole('button', { name: 'Connect what TMDB links to this' }).click();
	const dialog = page.getByRole('dialog', { name: 'Connect what Dune links' });
	await chooseWay(dialog, slug);
	await expect(dialog.getByText('only shows it once the connection type highlights')).toHaveCount(
		0
	);
	await dialog.getByRole('button', { name: 'Connect (1)' }).click();
	await expect(page.getByText('Connected 1 record')).toBeVisible();

	await page.goto(`/items/${film.id}`);
	await expect(page.getByText('Chani')).toBeVisible();
	await page.goto(`/items/${zendaya.id}`);
	await expect(page.getByText('Chani')).toBeVisible();
});
