import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Connecting two of the person's items from a source record's page (#368): a film that is theirs
 * and a person in its cast that is theirs, with no connection between them yet. The source is
 * answered by a mock; the items, the connection type and the connection are real.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

const providers = [
	{
		key: 'tmdb',
		label: 'TMDB',
		needs_api_key: true,
		attribution: null,
		website: 'https://www.themoviedb.org',
		kinds: [
			{ key: 'movie', label: 'Films' },
			{ key: 'person', label: 'People' }
		]
	}
];

async function setUp(
	page: Page,
	request: import('@playwright/test').APIRequestContext,
	connected: boolean
) {
	const filmType = await makeItemType(request, uniqueName('Film'));
	const personType = await makeItemType(request, uniqueName('Person'));
	const film = await makeItem(request, 'Dune', filmType.slug);
	const actor = await makeItem(request, 'Zendaya', personType.slug);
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
			target_types: [personType.slug]
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);
	if (connected) {
		const edge = await request.post('/api/v1/edges', {
			data: { source_id: film.id, target_id: actor.id, type: slug }
		});
		expect(edge.status(), await edge.text()).toBe(201);
	}
	await page.route('**/api/v1/enrichment/providers', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({
			json: {
				provider: 'tmdb',
				provider_label: 'TMDB',
				kind: 'movie',
				kind_label: 'Films',
				record: {
					external_id: '438631',
					title: 'Dune',
					details: ['2021'],
					image_url: null,
					url: null,
					item_ids: [film.id],
					edition_item_ids: []
				},
				summary: null,
				type_ids: [],
				pictures: [],
				groups: [
					{
						key: 'cast',
						label: 'Cast',
						kind: 'person',
						kind_label: 'People',
						type_ids: [],
						records: [
							{
								external_id: '1',
								title: 'Zendaya',
								details: ['Chani'],
								image_url: null,
								url: null,
								item_ids: [actor.id],
								edition_item_ids: []
							}
						]
					}
				]
			}
		})
	);
	return { film, actor, slug };
}

test('a linked record of yours that is not yet connected can be connected', async ({
	page,
	request
}) => {
	const { film, actor, slug } = await setUp(page, request, false);
	await page.goto('/sources/tmdb/movie/438631');

	const cast = page.getByRole('region', { name: 'Cast' });
	await expect(cast.getByRole('button', { name: 'Connect Dune to Zendaya' })).toBeVisible();
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/row-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/row-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await cast.getByRole('button', { name: 'Connect Dune to Zendaya' }).click();
	const dialog = page.getByRole('dialog', { name: 'Connect to Zendaya' });
	// Other connection types may fit these items too, so the one made here is chosen.
	await dialog.getByLabel('Dune').selectOption(slug);
	await expect(dialog.getByRole('option', { name: 'Stars' })).toBeAttached();
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/connect-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/connect-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await dialog.getByRole('button', { name: 'Connect', exact: true }).click();

	await expect(page.getByText('Connected to Zendaya')).toBeVisible();
	await expect(cast.getByRole('button', { name: 'Connect Dune to Zendaya' })).toHaveCount(0);
	const edges = await request.get('/api/v1/edges', { params: { node_id: film.id } });
	const found = (await edges.json()) as { source_id: string; target_id: string; type: string }[];
	expect(found).toEqual([
		expect.objectContaining({ source_id: film.id, target_id: actor.id, type: slug })
	]);
});

test('an item already connected to the record is not offered again', async ({ page, request }) => {
	await setUp(page, request, true);
	const read = page.waitForResponse((r) => r.url().includes('/api/v1/edges?'));
	await page.goto('/sources/tmdb/movie/438631');
	await read;

	const cast = page.getByRole('region', { name: 'Cast' });
	await expect(cast.getByText('Zendaya')).toBeVisible();
	await expect(cast.getByRole('button', { name: 'Connect Dune to Zendaya' })).toHaveCount(0);
});
