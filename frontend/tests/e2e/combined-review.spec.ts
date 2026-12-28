import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The review of all of an item's sources side by side (#965). The server is answered by the
 * page, so no source is needed.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const source = (provider: string, label: string) => ({
	provider,
	provider_label: label,
	kind: 'movie',
	kind_label: 'Films',
	link: {
		external_id: `${provider}-1`,
		kind: 'movie',
		fetched_at: '2026-12-05T12:00:00Z',
		applied_at: null
	},
	attribution: null,
	website: null,
	gave: [],
	search_hint: null
});

const state = (provider: string, label: string, over = {}) => ({
	provider,
	label,
	kind: 'movie',
	status: 'read',
	message: null,
	external_id: `${provider}-1`,
	linked: true,
	attribution: `Data from ${label}`,
	...over
});

const offers = (field: string, wiki: unknown, films: unknown) => [
	{ provider: 'wikidata', source_field: field, value: wiki },
	{ provider: 'tmdb', source_field: field, value: films }
];

const REVIEW = {
	version: '2026-12-05T12:00:00Z',
	fields: { length: 'Length', year: 'Year', name: 'Name' },
	own_fields: [],
	taken_keys: ['length', 'name', 'year'],
	choice_offers: [],
	pictures: [],
	has_cover: false,
	sources: [
		state('wikidata', 'Wikidata'),
		state('tmdb', 'TMDB'),
		state('open_library', 'Open Library', { status: 'not_matched', external_id: null })
	],
	rows: [
		{
			target: 'length',
			current: null,
			outcome: 'differ',
			offers: offers('length', 136, 150),
			proposed: 136,
			combined: false,
			chosen_from: ['wikidata'],
			default_pick: 'wikidata',
			status: 'new',
			ticked: true
		},
		{
			target: 'year',
			current: null,
			outcome: 'agree',
			offers: offers('year', '1999', '1999-03-31'),
			proposed: '1999-03-31',
			combined: false,
			chosen_from: ['tmdb'],
			default_pick: 'tmdb',
			status: 'new',
			ticked: true
		},
		{
			target: 'name',
			current: 'The Matrix',
			outcome: 'agree',
			offers: offers('title', 'The Matrix', 'The Matrix'),
			proposed: 'The Matrix',
			combined: false,
			chosen_from: ['wikidata', 'tmdb'],
			default_pick: 'wikidata',
			status: 'same',
			ticked: false
		}
	],
	placed: [],
	unmapped: [
		{
			provider: 'tmdb',
			source_field: 'tagline',
			value: 'Free your mind',
			options: [],
			new_kinds: ['text', 'longtext']
		}
	]
};

async function openReview(
	page: Page,
	itemId: string,
	applied: unknown[],
	review: object = REVIEW,
	result: object = {}
) {
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [source('wikidata', 'Wikidata'), source('tmdb', 'TMDB')]
		})
	);
	await page.route('**/enrichment/items/*/comparison', (route) => route.fulfill({ json: review }));
	await page.route('**/enrichment/items/*/comparison/apply', (route) => {
		applied.push(route.request().postDataJSON());
		return route.fulfill({
			json: {
				version: '2026-12-05T12:00:05Z',
				applied: ['length', 'year'],
				group_id: 'g1',
				pictures: 0,
				problems: [],
				...result
			}
		});
	});
	await page.goto(`/items/${itemId}`);
	await page.getByRole('button', { name: 'Fill in from all sources' }).click();
	return page.getByRole('dialog', { name: 'Fill in from your sources' });
}

test('the sources are compared and the picked values applied', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const applied: unknown[] = [];
	const dialog = await openReview(page, item.id, applied);

	await expect(dialog).toContainText('Sources differ');
	await expect(dialog).toContainText('Open Library: not linked to a record');
	await expect(dialog.getByRole('button', { name: 'Apply (2)' })).toBeEnabled();
	// What the item already has is out of the way until asked for.
	await expect(dialog.getByTestId('combined-row')).toHaveCount(2);
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/combined-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.screenshot({ path: `${shots}/combined-phone.png` });
	}
	await dialog.getByRole('button', { name: '1 already the same' }).click();
	await expect(dialog.getByTestId('combined-row')).toHaveCount(3);

	await dialog.getByLabel('Whose Length').selectOption('tmdb');
	await dialog.getByRole('button', { name: 'Apply (2)' }).click();

	await expect(page.getByText('Filled in 2 fields')).toBeVisible();
	expect(applied).toEqual([
		{
			version: REVIEW.version,
			fields: [
				{ target: 'length', provider: 'tmdb' },
				{ target: 'year', provider: 'tmdb' }
			],
			mappings: {}
		}
	]);
});

test('all source fields are shown on asking, and a placed one can be sent elsewhere', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const placed = {
		provider: 'tmdb',
		source_field: 'year',
		value: '1999',
		target: 'year',
		options: ['year', 'length'],
		new_kinds: [],
		needs_lookup: false,
		basis: 'similar_name'
	};
	const dialog = await openReview(page, item.id, [], { ...REVIEW, placed: [placed] });
	const asked: { mappings?: Record<string, Record<string, string>> }[] = [];
	await page.route('**/enrichment/items/*/comparison', (route) => {
		asked.push(route.request().postDataJSON());
		return route.fulfill({ json: { ...REVIEW, placed: [placed] } });
	});
	const toggle = dialog.getByRole('button', { name: 'All source fields (1 not placed)' });
	await expect(dialog.getByLabel('Where Year from TMDB goes')).toHaveCount(0);

	await toggle.click();

	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	const where = dialog.getByLabel('Where Year from TMDB goes');
	await expect(where).toHaveValue('year');
	await expect(dialog.getByTestId('source-field-why')).toHaveText('Similar name: Year');
	await where.selectOption({ label: 'Length' });
	await expect.poll(() => asked.at(-1)?.mappings).toEqual({ tmdb: { year: 'length' } });
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/all-fields-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${shots}/all-fields-phone.png` });
	}
});

test('a list is combined or taken from one source', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Record'));
	const item = await makeItem(request, 'Abbey Road', type.slug);
	const applied: unknown[] = [];
	const lists = {
		...REVIEW,
		fields: { genres: 'Genres', tracks: 'Tracks' },
		taken_keys: ['genres', 'name', 'tracks'],
		placed: [],
		unmapped: [],
		rows: [
			{
				target: 'genres',
				current: null,
				outcome: 'merged',
				combined: true,
				offers: offers('genres', ['Rock'], ['Rock', 'Pop']),
				proposed: ['Rock', 'Pop'],
				chosen_from: ['wikidata', 'tmdb'],
				default_pick: null,
				status: 'new',
				ticked: true
			},
			{
				target: 'tracks',
				current: null,
				outcome: 'differ',
				combined: false,
				offers: offers(
					'tracks',
					['A1. Come Together', 'A2. Something'],
					['A1. Come Together (4:21)', 'A2. Something (3:03)']
				),
				proposed: ['A1. Come Together', 'A2. Something'],
				chosen_from: ['wikidata'],
				default_pick: 'wikidata',
				status: 'new',
				ticked: true
			}
		]
	};
	const dialog = await openReview(page, item.id, applied, lists);
	await expect(dialog.getByTestId('combined-row')).toHaveCount(2);
	await expect(dialog.getByLabel('Whose Genres')).toHaveValue('');
	await dialog.getByLabel('Whose Tracks').selectOption('tmdb');
	await expect(dialog).toContainText('A1. Come Together (4:21)');
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.waitForTimeout(500);
		await page.screenshot({ path: `${shots}/lists-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(500);
		await page.screenshot({ path: `${shots}/lists-phone.png` });
	}
	await dialog.getByRole('button', { name: 'Apply (2)' }).click();

	await expect(page.getByText('Filled in 2 fields')).toBeVisible();
	expect(applied).toEqual([
		{
			version: REVIEW.version,
			fields: [{ target: 'genres' }, { target: 'tracks', provider: 'tmdb' }],
			mappings: {}
		}
	]);
});

test('one source alone offers no combined review', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({ json: [source('wikidata', 'Wikidata')] })
	);

	await page.goto(`/items/${item.id}`);

	await expect(page.getByTestId('item-sources')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Fill in from all sources' })).toHaveCount(0);
});

test('a value with nowhere to go can be given a field on this item', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const applied: unknown[] = [];
	const dialog = await openReview(page, item.id, applied);
	const added = {
		target: 'tagline',
		current: null,
		outcome: 'only',
		offers: [{ provider: 'tmdb', source_field: 'tagline', value: 'Free your mind' }],
		proposed: 'Free your mind',
		combined: false,
		chosen_from: ['tmdb'],
		default_pick: 'tmdb',
		status: 'new',
		ticked: true
	};
	// Asked again with the new field, the server answers with a row for it.
	await page.route('**/enrichment/items/*/comparison', (route) =>
		route.fulfill({
			json: route.request().postDataJSON().new_fields?.length
				? {
						...REVIEW,
						fields: { ...REVIEW.fields, tagline: 'Tagline' },
						own_fields: ['tagline'],
						taken_keys: [...REVIEW.taken_keys, 'tagline'],
						choice_offers: [],
						rows: [...REVIEW.rows, added],
						placed: [],
						unmapped: []
					}
				: REVIEW
		})
	);

	await dialog.getByRole('button', { name: 'All source fields (1 not placed)' }).click();
	await dialog.getByLabel('Where Tagline from TMDB goes').selectOption({
		label: 'Add to this item…'
	});
	await expect(dialog.getByLabel('Field name')).toHaveValue('Tagline');
	await expect(dialog.getByLabel('Field type')).toHaveValue('text');
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/add-field-form.png` });
	await dialog.getByRole('button', { name: 'Add field' }).click();

	await expect(dialog.getByText('New field on this item')).toBeVisible();
	await dialog.getByRole('button', { name: 'Apply (3)' }).click();
	await expect.poll(() => applied.length).toBe(1);
	expect(applied[0]).toMatchObject({
		new_fields: [{ key: 'tagline', label: 'Tagline', kind: 'text' }],
		mappings: { tmdb: { tagline: 'tagline' } }
	});
});

test('a place a source only names is looked up, chosen and sent (#1361)', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const item = await makeItem(request, 'Ann', type.slug);
	const truro = { lat: 50.2632, lon: -5.051, label: 'Truro, Cornwall, England' };
	const named = {
		provider: 'tmdb',
		source_field: 'place_of_birth',
		value: { label: 'Truro' },
		options: [],
		new_kinds: ['text'],
		needs_lookup: true
	};
	const chosen = {
		...named,
		value: truro,
		new_kinds: ['location', 'text'],
		needs_lookup: false
	};
	await page.route('**/api/v1/system/map', (route) =>
		route.fulfill({ json: { tiles: null, address_lookup: true } })
	);
	await page.route('**/api/v1/places/search', (route) =>
		route.fulfill({ json: { places: [truro] } })
	);
	const dialog = await openReview(page, item.id, [], { ...REVIEW, unmapped: [named] });
	const asked: unknown[] = [];
	await page.route('**/enrichment/items/*/comparison', (route) => {
		const body = route.request().postDataJSON();
		asked.push(body.places);
		return route.fulfill({
			json: { ...REVIEW, unmapped: [body.places?.tmdb ? chosen : named] }
		});
	});

	await dialog.getByRole('button', { name: 'All source fields (1 not placed)' }).click();
	await dialog.getByRole('button', { name: 'Find on map' }).click();
	await dialog.getByRole('button', { name: truro.label }).click();

	await expect(dialog.getByText('Looked up from “Truro”')).toBeVisible();
	await expect.poll(() => asked.at(-1)).toEqual({ tmdb: { place_of_birth: truro } });
	await expect(dialog.getByText('Place of birth: Truro, Cornwall, England')).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/place-lookup.png` });

	await dialog.getByRole('button', { name: 'Remove the place looked up from Truro' }).click();
	await expect(dialog.getByRole('button', { name: 'Find on map' })).toBeVisible();
});

test('backing out of a new field leaves it to be asked for again', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const dialog = await openReview(page, item.id, []);
	await dialog.getByRole('button', { name: 'All source fields (1 not placed)' }).click();
	const place = dialog.getByLabel('Where Tagline from TMDB goes');

	await place.selectOption({ label: 'Add to this item…' });
	await dialog.getByRole('button', { name: 'Not now' }).click();

	await expect(place).toHaveValue('');
	await place.selectOption({ label: 'Add to this item…' });
	await expect(dialog.getByLabel('Field name')).toBeVisible();
});

test('the sources card says what each source gave (#965)', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					...source('wikidata', 'Wikidata'),
					gave: ['Description', 'Year'],
					gave_keys: ['description', 'year']
				},
				source('tmdb', 'TMDB')
			]
		})
	);

	await page.goto(`/items/${item.id}`);

	const card = page.getByTestId('item-sources');
	const gave = card.getByTestId('source-gave');
	await expect(gave).toContainText('Gave:');
	await expect(gave.getByRole('listitem')).toHaveText(['Description', 'Year']);
	await expect(card.getByTestId('source-gave')).toHaveCount(1);
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.screenshot({ path: `${shots}/gave-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(600);
		await card.screenshot({ path: `${shots}/gave-phone.png` });
	}
});

test('a value that is not a choice yet is added only when ticked (#965)', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const asked: Record<string, unknown>[] = [];
	const applied: Record<string, unknown>[] = [];
	const offer = {
		provider: 'wikidata',
		source_field: 'genres',
		target: 'genres',
		value: 'Western'
	};
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({ json: [source('wikidata', 'Wikidata'), source('tmdb', 'TMDB')] })
	);
	await page.route('**/enrichment/items/*/comparison', (route) => {
		const body = route.request().postDataJSON() as { new_choices?: unknown[] };
		asked.push(body);
		const added = (body.new_choices?.length ?? 0) > 0;
		return route.fulfill({
			json: {
				...REVIEW,
				fields: { ...REVIEW.fields, genres: 'Genres' },
				choice_offers: added ? [] : [offer],
				rows: added
					? [
							...REVIEW.rows,
							{
								target: 'genres',
								current: null,
								outcome: 'only',
								offers: [{ provider: 'wikidata', source_field: 'genres', value: ['Western'] }],
								proposed: ['Western'],
								combined: false,
								chosen_from: ['wikidata'],
								default_pick: 'wikidata',
								status: 'new',
								ticked: true
							}
						]
					: REVIEW.rows
			}
		});
	});
	await page.route('**/enrichment/items/*/comparison/apply', (route) => {
		applied.push(route.request().postDataJSON());
		return route.fulfill({
			json: { version: '2026-12-05T12:00:05Z', applied: ['genres'], group_id: null }
		});
	});
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Fill in from all sources' }).click();
	const dialog = page.getByRole('dialog', { name: 'Fill in from your sources' });

	const add = dialog.getByLabel('Add “Western” to Genres');
	await expect(add).not.toBeChecked();
	await expect(dialog.getByRole('button', { name: 'Apply (2)' })).toBeEnabled();
	await add.check();
	await expect(dialog.getByRole('button', { name: 'Apply (3)' })).toBeEnabled();
	await expect(add).toBeChecked();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await add.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/choices-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await add.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/choices-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await dialog.getByRole('button', { name: 'Apply (3)' }).click();

	await expect.poll(() => applied.length).toBe(1);
	expect(applied[0]).toMatchObject({ new_choices: [{ target: 'genres', value: 'Western' }] });
	expect(asked[0]).not.toHaveProperty('new_choices.0');
});

const PIXEL = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
	'base64'
);

const PICTURED = {
	...REVIEW,
	rows: [],
	placed: [],
	unmapped: [],
	pictures: [
		{
			provider: 'open_library',
			label: 'Open Library',
			ref: 'cover-1',
			image_url: '/api/v1/enrichment/sources/open_library/images/cover-1',
			saved: false
		},
		{
			provider: 'wikidata',
			label: 'Wikidata',
			ref: 'photo-1',
			image_url: '/api/v1/enrichment/sources/wikidata/images/photo-1',
			saved: true
		}
	]
};

async function openPictured(page: Page, itemId: string, applied: unknown[], review: object) {
	await page.route('**/enrichment/sources/*/images/*', (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	return openReview(page, itemId, applied, review, { applied: [], pictures: 1 });
}

test('the pictures sources offer are kept when ticked, the first as the cover of an item with none', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const applied: unknown[] = [];
	const dialog = await openPictured(page, item.id, applied, PICTURED);

	const pictures = dialog.getByTestId('review-pictures');
	await expect(pictures).toContainText('A picture may carry its publisher');
	await expect(pictures.getByTestId('review-picture')).toHaveCount(2);
	// A copy the item already holds is not offered again.
	await expect(pictures.getByText('Already saved')).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Apply (0)' })).toBeDisabled();

	await pictures.getByLabel('Keep this picture').check();
	await expect(pictures.getByLabel('Use as cover')).toBeChecked();
	await expect(dialog.getByRole('button', { name: 'Apply (1)' })).toBeEnabled();
	await dialog.getByRole('button', { name: 'Apply (1)' }).click();

	await expect(page.getByText('Kept 1 picture')).toBeVisible();
	expect(applied).toEqual([
		{
			version: REVIEW.version,
			fields: [],
			mappings: {},
			pictures: [{ provider: 'open_library', ref: 'cover-1', as_cover: true }]
		}
	]);
});

test('a picture does not replace a cover the item has unless that is chosen', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	const applied: unknown[] = [];
	const dialog = await openPictured(page, item.id, applied, { ...PICTURED, has_cover: true });

	const pictures = dialog.getByTestId('review-pictures');
	await pictures.getByLabel('Keep this picture').check();
	await expect(pictures.getByLabel('Use as cover instead')).not.toBeChecked();
	await dialog.getByRole('button', { name: 'Apply (1)' }).click();
	await expect(page.getByText('Kept 1 picture')).toBeVisible();
	expect(applied).toHaveLength(1);
	expect((applied[0] as { pictures: unknown[] }).pictures).toEqual([
		{ provider: 'open_library', ref: 'cover-1', as_cover: false }
	]);
});

test('a picture the source cannot serve is not offered', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await page.route('**/enrichment/sources/*/images/*', (route) =>
		route.fulfill({ body: PIXEL, contentType: 'image/png' })
	);
	// The later route wins.
	await page.route('**/enrichment/sources/open_library/images/*', (route) =>
		route.fulfill({ status: 404 })
	);
	const dialog = await openReview(page, item.id, [], PICTURED);

	await expect(dialog.getByTestId('review-picture')).toHaveCount(1);
	await expect(dialog.getByText('Already saved')).toBeVisible();
});

test('one field a source gave is taken back from the sources card, with an undo', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	let gave = ['Description', 'Year'];
	let keys = ['description', 'year'];
	const taken: string[] = [];
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [{ ...source('wikidata', 'Wikidata'), gave, gave_keys: keys }]
		})
	);
	await page.route('**/enrichment/items/*/sources/wikidata/fields/*', (route) => {
		taken.push(route.request().url().split('/').pop() ?? '');
		gave = ['Description'];
		keys = ['description'];
		return route.fulfill({
			json: { version: '2026-12-05T12:00:09Z', group_id: '00000000-0000-7000-8000-0000000000a9' }
		});
	});
	let undone = 0;
	await page.route('**/nodes/runs/00000000-0000-7000-8000-0000000000a9/undo', (route) => {
		undone += 1;
		gave = ['Description', 'Year'];
		keys = ['description', 'year'];
		return route.fulfill({
			json: {
				run_id: '00000000-0000-7000-8000-0000000000a9',
				undo_run_id: '00000000-0000-7000-8000-0000000000aa',
				items: [{ item_id: 'i', restored: ['year'], reversed: false, skipped: [] }]
			}
		});
	});
	await page.goto(`/items/${item.id}`);

	const card = page.getByTestId('item-sources');
	await card.getByRole('button', { name: 'Take back Year from Wikidata' }).click();

	await expect(page.getByText('Took back Year from Wikidata')).toBeVisible();
	expect(taken).toEqual(['year']);
	await expect(card.getByTestId('source-gave').getByRole('listitem')).toHaveText(['Description']);
	await page.getByRole('button', { name: 'Undo', exact: true }).click();
	await expect(card.getByTestId('source-gave').getByRole('listitem')).toHaveText([
		'Description',
		'Year'
	]);
	expect(undone).toBe(1);
});

test('a field that changed since is left alone, and the person is told', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'The Matrix', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [{ ...source('wikidata', 'Wikidata'), gave: ['Year'], gave_keys: ['year'] }]
		})
	);
	await page.route('**/enrichment/items/*/sources/wikidata/fields/*', (route) =>
		route.fulfill({
			status: 409,
			contentType: 'application/problem+json',
			json: {
				type: 'about:blank',
				title: 'NothingToTakeBackError',
				status: 409,
				detail: 'This field no longer holds what the source gave.'
			}
		})
	);
	await page.goto(`/items/${item.id}`);

	await page.getByRole('button', { name: 'Take back Year from Wikidata' }).click();

	await expect(page.getByText('Year has changed since')).toBeVisible();
});
