import { test, expect, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A source record's page (#1009): the record, what its source links to it, which of those are
 * yours, and a filter for what is missing. The sources are answered by mocks, so the test needs
 * no outside service.
 */

const providers = [
	{
		key: 'tmdb',
		label: 'TMDB',
		needs_api_key: true,
		attribution: 'This product uses the TMDB API but is not endorsed or certified by TMDB.',
		website: 'https://www.themoviedb.org',
		kinds: [
			{ key: 'movie', label: 'Films' },
			{ key: 'person', label: 'People' }
		]
	}
];

const PICTURE = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
	'base64'
);

const OWNED = '01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20';

const person = (
	id: string,
	name: string,
	role: string,
	items: string[] = [],
	editions: string[] = []
) => ({
	external_id: id,
	title: name,
	details: [role],
	image_url: `/api/v1/enrichment/providers/tmdb/images/p${id}.jpg`,
	url: `https://www.themoviedb.org/person/${id}`,
	item_ids: items,
	edition_item_ids: editions
});

function dune(personTypes: string[], filmTypes: string[]) {
	return {
		provider: 'tmdb',
		provider_label: 'TMDB',
		kind: 'movie',
		kind_label: 'Films',
		record: {
			external_id: '438631',
			title: 'Dune',
			details: ['2021'],
			image_url: '/api/v1/enrichment/providers/tmdb/images/dune.jpg',
			url: 'https://www.themoviedb.org/movie/438631',
			item_ids: [] as string[],
			edition_item_ids: [] as string[]
		},
		summary: 'Paul Atreides travels to the most dangerous planet in the universe.',
		type_ids: filmTypes,
		groups: [
			{
				key: 'directors',
				label: 'Directed by',
				kind: 'person',
				kind_label: 'People',
				type_ids: personTypes,
				records: [person('137427', 'Denis Villeneuve', 'Director', [OWNED])]
			},
			{
				key: 'cast',
				label: 'Cast',
				kind: 'person',
				kind_label: 'People',
				type_ids: personTypes,
				records: [
					person('1190668', 'Timothée Chalamet', 'Paul Atreides'),
					person('933238', 'Rebecca Ferguson', 'Lady Jessica Atreides')
				]
			}
		],
		pictures: [
			{
				provider: 'tmdb',
				provider_label: 'TMDB',
				kind: 'movie',
				external_id: '438631',
				image_url: '/api/v1/enrichment/providers/tmdb/images/dune.jpg',
				url: 'https://www.themoviedb.org/movie/438631'
			}
		]
	};
}

const { makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

async function mock(page: Page, personTypes: string[] = [], filmTypes: string[] = []) {
	await page.route('**/api/v1/enrichment/providers/tmdb/images/*', (route) =>
		route.fulfill({ contentType: 'image/png', body: PICTURE })
	);
	await page.route('**/api/v1/enrichment/providers', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({ json: dune(personTypes, filmTypes) })
	);
}

test('a record shows what its source links to it, and which are yours', async ({
	page,
	request
}) => {
	const people = await makeItemType(request, uniqueName('Person'));
	await mock(page, [people.id]);
	await page.goto('/sources/tmdb/movie/438631');

	await expect(page.getByRole('heading', { name: 'Dune', level: 1 })).toBeVisible();
	await expect(page.getByText('Paul Atreides travels')).toBeVisible();
	await expect(page.getByRole('img', { name: 'Dune at TMDB' })).toHaveJSProperty('naturalWidth', 1);
	await expect(page.getByRole('link', { name: 'Open at TMDB' })).toHaveAttribute(
		'href',
		'https://www.themoviedb.org/movie/438631'
	);

	const directors = page.getByRole('region', { name: 'Directed by' });
	await expect(directors.getByText('You have it')).toBeVisible();
	await expect(directors.getByRole('button', { name: 'Open Denis Villeneuve' })).toBeVisible();
	const cast = page.getByRole('region', { name: 'Cast' });
	await expect(cast.getByText('You have none of these')).toBeVisible();
	await expect(
		cast.getByRole('button', { name: `Add Timothée Chalamet as ${people.label}` })
	).toBeVisible();
	// Each linked record opens its own page.
	await expect(cast.getByRole('link', { name: 'Timothée Chalamet', exact: true })).toHaveAttribute(
		'href',
		'/sources/tmdb/person/1190668'
	);
	await expect(page.getByText(/not endorsed or certified by TMDB/)).toBeVisible();
});

test('the filter shows only what is missing, or only what is yours', async ({ page }) => {
	await mock(page);
	await page.goto('/sources/tmdb/movie/438631');

	await expect(page.getByRole('button', { name: 'Missing 2' })).toBeVisible();
	await page.getByRole('button', { name: 'Missing 2' }).click();
	await expect(page).toHaveURL(/\/sources\/tmdb\/movie\/438631\?show=missing$/);
	await expect(page.getByRole('region', { name: 'Directed by' })).toHaveCount(0);
	await expect(page.getByRole('region', { name: 'Cast' }).getByRole('listitem')).toHaveCount(2);

	await page.getByRole('button', { name: 'Yours 1' }).click();
	await expect(page.getByRole('region', { name: 'Cast' })).toHaveCount(0);
	await expect(page.getByRole('region', { name: 'Directed by' })).toBeVisible();

	await page.getByRole('button', { name: 'All 3' }).click();
	await expect(page).toHaveURL(/\/sources\/tmdb\/movie\/438631$/);
	// No type takes people here, so they can only be looked at.
	await expect(page.getByText(/None of your item types takes people from TMDB\s+yet/)).toHaveCount(
		2
	);
});

test('a record the source does not have says so', async ({ page }) => {
	await page.route('**/api/v1/enrichment/providers', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/1/lookup', (route) =>
		// The app's own errors are problem JSON; a bare 404 would read as a proxy standing in.
		route.fulfill({
			status: 404,
			contentType: 'application/problem+json',
			body: JSON.stringify({ title: 'Not Found', status: 404, detail: 'No such record.' })
		})
	);
	await page.goto('/sources/tmdb/movie/1');

	await expect(page.getByText("This record isn't there")).toBeVisible();
});

test('a result on the Sources page opens its record page from its title', async ({ page }) => {
	await mock(page);
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/search', (route) =>
		route.fulfill({
			json: { items: [dune([], []).record], next_cursor: null, type_ids: [] }
		})
	);
	await page.goto('/sources?q=dune&kind=tmdb%3Amovie');

	await page.getByRole('link', { name: 'Dune', exact: true }).click();

	await expect(page).toHaveURL(/\/sources\/tmdb\/movie\/438631$/);
	await expect(page.getByRole('heading', { name: 'Dune', level: 1 })).toBeVisible();
});

test('a picture a source cannot give is left out', async ({ page }) => {
	await mock(page);
	const record = dune([], []);
	record.pictures.push({
		provider: 'open_library',
		provider_label: 'Open Library',
		kind: 'author',
		external_id: 'OL1A',
		image_url: '/api/v1/enrichment/providers/open_library/images/OL1A',
		url: 'https://openlibrary.org/authors/OL1A'
	});
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({ json: record })
	);
	await page.route('**/api/v1/enrichment/providers/open_library/images/*', (route) =>
		route.fulfill({
			status: 404,
			contentType: 'application/problem+json',
			body: JSON.stringify({ title: 'Not Found', status: 404 })
		})
	);
	await page.goto('/sources/tmdb/movie/438631');

	const pictures = page.getByRole('list', { name: 'Pictures from your sources' });
	await expect(pictures.getByRole('img')).toHaveCount(1);
	await expect(pictures.getByRole('img', { name: 'Dune at TMDB' })).toBeVisible();
});

test('a book you have in another edition says so, links to it, and counts as yours', async ({
	page
}) => {
	await mock(page);
	const record = dune([], []);
	record.groups[1].records[1] = person('933238', 'Rebecca Ferguson', 'Lady Jessica', [], [OWNED]);
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({ json: record })
	);
	await page.goto('/sources/tmdb/movie/438631');

	const cast = page.getByRole('region', { name: 'Cast' });
	await expect(cast.getByRole('link', { name: 'You have another edition' })).toHaveAttribute(
		'href',
		`/items/${OWNED}`
	);
	await expect(cast.getByText('You have 1 of 2')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Missing 1' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Yours 2' })).toBeVisible();
});

const wikidata = {
	key: 'wikidata',
	label: 'Wikidata',
	needs_api_key: false,
	attribution: 'Data from Wikidata, available under CC0.',
	website: 'https://www.wikidata.org',
	kinds: [{ key: 'movie', label: 'Films' }]
};

const ELSEWHERE = '**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/elsewhere';

const elsewhere = (records: object[], failure: string | null = null) => ({
	provider: 'wikidata',
	provider_label: 'Wikidata',
	kind: 'movie',
	kind_label: 'Films',
	type_ids: [],
	records,
	failure,
	has_more: false
});

for (const width of [1280, 390]) {
	test(`the record at your other sources is shown as the page opens at ${width}px`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 800 });
		await mock(page);
		await page.route('**/api/v1/enrichment/providers', (route) =>
			route.fulfill({ json: [...providers, wikidata] })
		);
		let asked = 0;
		await page.route(ELSEWHERE, (route) => {
			asked += 1;
			return route.fulfill({
				json: [
					elsewhere([
						{
							external_id: 'Q60834962',
							title: 'Dune',
							details: ['2021 film'],
							image_url: null,
							url: 'https://www.wikidata.org/wiki/Q60834962',
							item_ids: [OWNED],
							edition_item_ids: []
						}
					])
				]
			});
		});
		await page.goto('/sources/tmdb/movie/438631');

		const there = page.getByRole('region', { name: 'Also at Wikidata' });
		await expect(there.getByText('You have it')).toBeVisible();
		await expect(there.getByRole('button', { name: 'Open Dune' })).toBeVisible();
		await expect(there.getByRole('link', { name: 'Dune', exact: true })).toHaveAttribute(
			'href',
			'/sources/wikidata/movie/Q60834962'
		);
		await expect(page.getByText('Data from Wikidata, available under CC0.')).toBeVisible();
		await expect(page.getByRole('button', { name: 'Try your other sources again' })).toHaveCount(0);
		expect(asked).toBe(1);
		if (process.env.SHOTS_DIR) {
			await there.scrollIntoViewIfNeeded();
			await page.screenshot({ path: `${process.env.SHOTS_DIR}/elsewhere-auto-${width}.png` });
		}
	});
}

test('a source that cannot be asked says so and can be tried again', async ({ page }) => {
	await mock(page);
	await page.route('**/api/v1/enrichment/providers', (route) =>
		route.fulfill({ json: [...providers, wikidata] })
	);
	let answer: object[] = [elsewhere([], 'Wikidata could not be reached just now.')];
	let asked = 0;
	await page.route(ELSEWHERE, (route) => {
		asked += 1;
		return route.fulfill({ json: answer });
	});
	await page.goto('/sources/tmdb/movie/438631');

	await expect(
		page.getByRole('region', { name: 'Also at Wikidata' }).getByText('could not be reached')
	).toBeVisible();

	// A failure can be tried again; a record no other source knows then shows nothing.
	answer = [];
	await page.getByRole('button', { name: 'Try your other sources again' }).click();
	await expect(page.getByRole('region', { name: 'Also at Wikidata' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Try your other sources again' })).toHaveCount(0);
	expect(asked).toBe(2);
});

test('with one source there is nowhere else to look', async ({ page }) => {
	await mock(page);
	await page.goto('/sources/tmdb/movie/438631');

	await expect(page.getByRole('heading', { name: 'Dune', level: 1 })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Try your other sources again' })).toHaveCount(0);
});

const dunesSources = (linked: boolean) => [
	{
		provider: 'tmdb',
		provider_label: 'TMDB',
		kind: 'movie',
		kind_label: 'Films',
		link: linked
			? { external_id: '438631', kind: 'movie', fetched_at: '2026-12-01T12:00:00Z' }
			: null,
		attribution: null,
		gave: [],
		search_hint: null
	}
];

test('a record known to be yours by a shared id can be linked from its page', async ({ page }) => {
	await mock(page);
	const record = dune([], []);
	record.record.item_ids = [OWNED];
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({ json: record })
	);
	await page.route(`**/api/v1/enrichment/items/${OWNED}/sources`, (route) =>
		route.fulfill({ json: dunesSources(false) })
	);
	let sent: unknown = null;
	await page.route(`**/api/v1/enrichment/items/${OWNED}/links/tmdb`, (route) => {
		sent = route.request().postDataJSON();
		return route.fulfill({
			json: { external_id: '438631', kind: 'movie', fetched_at: '2026-12-01T12:00:00Z' }
		});
	});
	await page.goto('/sources/tmdb/movie/438631');

	await expect(page.getByRole('button', { name: 'Open Dune' })).toBeVisible();
	const link = page.getByRole('button', { name: 'Link your item to Dune at TMDB' });
	await link.click();

	await expect(link).toHaveCount(0);
	expect(sent).toEqual({ external_id: '438631' });
});

test('a record your item is already linked to offers no link', async ({ page }) => {
	await mock(page);
	const record = dune([], []);
	record.record.item_ids = [OWNED];
	await page.route('**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup', (route) =>
		route.fulfill({ json: record })
	);
	let read = false;
	await page.route(`**/api/v1/enrichment/items/${OWNED}/sources`, (route) => {
		read = true;
		return route.fulfill({ json: dunesSources(true) });
	});
	await page.goto('/sources/tmdb/movie/438631');

	await expect.poll(() => read).toBe(true);
	await expect(page.getByRole('button', { name: 'Open Dune' })).toBeVisible();
	await expect(page.getByRole('button', { name: /^Link your item/ })).toHaveCount(0);
});

for (const width of [1280, 390]) {
	test(`a long filmography shows the first few and the rest on request at ${width}px`, async ({
		page
	}) => {
		await page.setViewportSize({ width, height: 800 });
		await mock(page);
		const record = dune([], []);
		const films = Array.from({ length: 45 }, (_, n) => ({
			external_id: String(5000 + n),
			title: `Film ${n + 1}`,
			details: [`${2000 + (n % 20)} · Part ${n + 1}`],
			image_url: `/api/v1/enrichment/providers/tmdb/images/f${n}.jpg`,
			url: `https://www.themoviedb.org/movie/${5000 + n}`,
			item_ids: [] as string[],
			edition_item_ids: [] as string[]
		}));
		record.groups = [
			{
				key: 'films',
				label: 'Films',
				kind: 'movie',
				kind_label: 'Films',
				type_ids: [],
				records: films,
				total: 612
			} as (typeof record.groups)[number]
		];
		await page.route(
			'**/api/v1/enrichment/sources/tmdb/kinds/movie/records/438631/lookup',
			(route) => route.fulfill({ json: record })
		);
		await page.goto('/sources/tmdb/movie/438631');

		const group = page.getByRole('region', { name: 'Films' });
		await expect(group.getByRole('listitem')).toHaveCount(20);
		await group.getByRole('button', { name: 'Show all 45' }).scrollIntoViewIfNeeded();
		if (process.env.SHOTS_DIR) {
			await page.screenshot({
				path: `${process.env.SHOTS_DIR}/credits-collapsed-${width}.png`
			});
		}

		await group.getByRole('button', { name: 'Show all 45' }).click();

		await expect(group.getByText('Showing the first 45 of 612.')).toBeVisible();
		await expect(group.getByRole('listitem')).toHaveCount(45);
		await expect(group.getByRole('button', { name: /Show all/ })).toHaveCount(0);
	});
}
