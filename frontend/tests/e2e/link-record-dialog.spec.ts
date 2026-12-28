import { expect, test, type Page } from './fixtures';
import { ownedData, SOURCE_SEARCH, sourcePage, uniqueName } from './helpers';

/**
 * The link search with a long list of results: the credit and Cancel stay at the bottom of the
 * dialog, in view, and it is the results that scroll. The server is answered by the page, so the
 * list is long whatever a source has.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const CREDIT = 'This application uses TMDB and the TMDB APIs but is not endorsed.';

const results = Array.from({ length: 15 }, (_, n) => ({
	external_id: String(100 + n),
	title: `Star Trek ${n + 1}`,
	details: [String(1970 + n), 'A long line that tells this record apart from the others.'],
	image_url: null,
	url: `https://www.themoviedb.org/movie/${100 + n}`
}));

async function openDialog(
	page: Page,
	request: Parameters<typeof makeItemType>[0],
	linkedElsewhere = true
) {
	const type = await makeItemType(request, uniqueName('Film'));
	const item = await makeItem(request, 'Star Trek', type.slug);
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					link: null,
					attribution: CREDIT,
					website: null,
					gave: [],
					search_hint: null
				},
				...(linkedElsewhere
					? [
							{
								provider: 'wikidata',
								provider_label: 'Wikidata',
								kind: 'movie',
								kind_label: 'Films',
								link: {
									external_id: 'Q1',
									kind: 'movie',
									fetched_at: '2026-12-01T12:00:00Z'
								},
								attribution: null,
								gave: [],
								search_hint: null
							}
						]
					: [])
			]
		})
	);
	await page.route(SOURCE_SEARCH, (route) =>
		route.fulfill({
			json: sourcePage(results.map((record, n) => ({ record, others: n === 1 ? 2 : 0 })))
		})
	);
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: /Link to a record at TMDB/ }).click();
	await expect(
		page.getByRole('button', { name: 'Choose Star Trek 1 at TMDB', exact: true })
	).toBeVisible();
	return page.getByRole('dialog');
}

for (const [name, size] of [
	['a desktop window', { width: 1000, height: 600 }],
	['a phone', { width: 390, height: 700 }]
] as const) {
	test(`the credit and Cancel stay in view with a long list on ${name}`, async ({
		page,
		request
	}) => {
		await page.setViewportSize(size);
		const dialog = await openDialog(page, request);
		const cancel = dialog.getByRole('button', { name: 'Cancel' });
		const credit = dialog.getByText(CREDIT);

		// Both are inside the window, and inside the dialog, without scrolling to them.
		for (const part of [cancel, credit]) {
			await expect(part).toBeInViewport({ ratio: 1 });
		}
		const before = await cancel.boundingBox();

		// The results scroll under them, and they do not move.
		const list = dialog.getByRole('list').first();
		const scroller = list.locator('xpath=..');
		await scroller.evaluate((el) => el.scrollTo({ top: el.scrollHeight }));
		await expect(
			dialog.getByRole('button', { name: 'Choose Star Trek 15 at TMDB', exact: true })
		).toBeInViewport();
		const after = await cancel.boundingBox();
		expect(after?.y).toBe(before?.y);
		await expect(cancel).toBeInViewport({ ratio: 1 });
	});
}

test('Cancel closes the dialog', async ({ page, request }) => {
	const dialog = await openDialog(page, request);

	await dialog.getByRole('button', { name: 'Cancel' }).click();

	await expect(dialog).toBeHidden();
});

test('each result links to its record at the source, and the link is not the choice', async ({
	page,
	request
}) => {
	const dialog = await openDialog(page, request);
	let linked = false;
	await page.route('**/enrichment/items/*/links/*', (route) => {
		linked = true;
		return route.fulfill({
			json: { external_id: '101', kind: 'movie', fetched_at: '2026-12-01T12:00:00Z' }
		});
	});

	const open = dialog.getByRole('link', { name: 'Open Star Trek 2 at TMDB, in a new tab' });
	await expect(open).toHaveAttribute('href', 'https://www.themoviedb.org/movie/101');
	await expect(open).toHaveAttribute('target', '_blank');
	expect(linked).toBe(false);

	// Anywhere else on the card is the choice: the button stretches over it, so Playwright's
	// "something else is in the way" check is skipped and the click lands where a hand would.
	const popups: unknown[] = [];
	page.on('popup', (popup) => popups.push(popup));
	await dialog.getByText('Star Trek 2', { exact: true }).click({ force: true });
	// It opens a look at the record first, and nothing is linked until that is confirmed.
	await expect(dialog.getByRole('button', { name: 'Back to the results' })).toBeVisible();
	expect(linked).toBe(false);
	await dialog.getByRole('button', { name: 'Link this one' }).click();
	await expect.poll(() => linked).toBe(true);
	expect(popups).toEqual([]);
});

test('a long title wraps, so none is cut short', async ({ page, request }) => {
	await page.setViewportSize({ width: 390, height: 800 });
	const dialog = await openDialog(page, request);

	const cut = await dialog.evaluate(
		(el) =>
			[...el.querySelectorAll<HTMLElement>('[data-slot="source-record-card"] *')].filter(
				(node) => getComputedStyle(node).textOverflow === 'ellipsis'
			).length
	);

	expect(cut).toBe(0);
});

const SAME = 'Same record as your other links';

async function suggest(page: Page, records: object[], failure: string | null = null) {
	await page.route('**/enrichment/items/*/suggestions', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'movie',
					kind_label: 'Films',
					type_ids: [],
					failure,
					has_more: false,
					records
				}
			]
		})
	);
}

const same = { ...results[2], item_ids: [], edition_item_ids: [] };

test('the record a shared id identifies is shown first, once, and can be linked', async ({
	page,
	request
}) => {
	await suggest(page, [same]);
	const dialog = await openDialog(page, request);
	let sent: unknown = null;
	await page.route('**/enrichment/items/*/links/*', (route) => {
		sent = route.request().postDataJSON();
		return route.fulfill({
			json: { external_id: '102', kind: 'movie', fetched_at: '2026-12-01T12:00:00Z' }
		});
	});

	const pinned = dialog.getByRole('region', { name: SAME });
	await expect(pinned.getByText('Star Trek 3', { exact: true })).toBeVisible();
	await expect(
		dialog.getByRole('button', { name: 'Choose Star Trek 3 at TMDB', exact: true })
	).toHaveCount(1);
	await expect(
		dialog.getByRole('button', { name: /^Choose Star Trek/ }).first()
	).toHaveAccessibleName('Choose Star Trek 3 at TMDB');
	// Nothing is linked until it is picked.
	expect(sent).toBeNull();

	await pinned.getByRole('button', { name: 'Choose Star Trek 3' }).click();
	await dialog.getByRole('button', { name: 'Link this one' }).click();

	await expect.poll(() => sent).toEqual({ external_id: '102' });
});

for (const [name, records, failure] of [
	['no shared id finds one', [], null],
	['the source cannot be asked', [], 'TMDB could not be reached.']
] as const) {
	test(`nothing is pinned when ${name}`, async ({ page, request }) => {
		await suggest(page, [...records], failure);
		const dialog = await openDialog(page, request);

		await expect(dialog.getByRole('button', { name: /^Choose Star Trek/ })).toHaveCount(15);
		await expect(dialog.getByRole('region', { name: SAME })).toHaveCount(0);
		await expect(dialog.getByText('could not be reached')).toHaveCount(0);
	});
}

test('an item linked nowhere has no shared id to ask by', async ({ page, request }) => {
	let asked = false;
	await page.route('**/enrichment/items/*/suggestions', (route) => {
		asked = true;
		return route.fulfill({ json: [] });
	});
	const dialog = await openDialog(page, request, false);

	await expect(dialog.getByRole('button', { name: /^Choose Star Trek/ })).toHaveCount(15);
	expect(asked).toBe(false);
});

test('a result says when other items are already matched to it', async ({ page, request }) => {
	const dialog = await openDialog(page, request);

	await expect(dialog.getByTestId('also-matched')).toHaveCount(1);
	await expect(dialog.getByTestId('also-matched')).toHaveText('Also matched to 2 other items');
});

test('Show more reads the next page and adds it below, until the source has no more', async ({
	page,
	request
}) => {
	const dialog = await openDialog(page, request);
	const cursors: (string | null)[] = [];
	await page.route(SOURCE_SEARCH, (route) => {
		const { cursor = null } = route.request().postDataJSON() as { cursor?: string };
		cursors.push(cursor);
		return route.fulfill({
			json: cursor
				? sourcePage([{ record: { ...results[0], external_id: '900', title: 'Star Trek Beyond' } }])
				: sourcePage(
						results.slice(0, 2).map((record) => ({ record })),
						'next-page'
					)
		});
	});
	await dialog.getByRole('button', { name: 'Search' }).click();
	await expect(dialog.getByText('Star Trek 2', { exact: true })).toBeVisible();

	await dialog.getByRole('button', { name: 'Show more' }).click();

	await expect(dialog.getByText('Star Trek Beyond', { exact: true })).toBeVisible();
	await expect(dialog.getByText('Star Trek 1', { exact: true })).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Show more' })).toBeHidden();
	expect(cursors).toEqual([null, 'next-page']);
});

test('a page with nothing offered for the item still lets the person read on', async ({
	page,
	request
}) => {
	const dialog = await openDialog(page, request);
	await page.route(SOURCE_SEARCH, (route) => {
		const { cursor } = route.request().postDataJSON() as { cursor?: string };
		return route.fulfill({
			json: cursor
				? sourcePage([{ record: { ...results[0], external_id: '900', title: 'Star Trek Beyond' } }])
				: sourcePage([], 'next-page')
		});
	});
	await dialog.getByRole('button', { name: 'Search' }).click();

	await expect(
		dialog.getByText('None of the first results at TMDB could be this item.')
	).toBeVisible();
	await expect(dialog.getByText(/Nothing found at TMDB/)).toHaveCount(0);
	await dialog.getByRole('button', { name: 'Show more' }).click();

	await expect(dialog.getByText('Star Trek Beyond', { exact: true })).toBeVisible();
	await expect(
		dialog.getByText('None of the first results at TMDB could be this item.')
	).toBeHidden();
});

test('reopening the dialog keeps what was last searched for', async ({ page, request }) => {
	const dialog = await openDialog(page, request);
	const box = dialog.getByLabel(/Search/).first();
	await box.fill('Wrath of Khan');
	await dialog.getByRole('button', { name: 'Search' }).click();
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toBeHidden();

	await page.getByRole('button', { name: /Link to a record at TMDB/ }).click();

	await expect(
		page
			.getByRole('dialog')
			.getByLabel(/Search/)
			.first()
	).toHaveValue('Wrath of Khan');
});

test('a picked record is looked at first, and Back returns to the same results', async ({
	page,
	request
}) => {
	const dialog = await openDialog(page, request);
	await page.route('**/enrichment/sources/tmdb/kinds/movie/records/*/lookup', (route) =>
		route.fulfill({
			json: {
				provider: 'tmdb',
				provider_label: 'TMDB',
				kind: 'movie',
				kind_label: 'Films',
				record: { ...results[0], item_ids: [], edition_item_ids: [] },
				summary: 'The crew of the Enterprise meets a probe.',
				type_ids: [],
				related: []
			}
		})
	);

	await dialog.getByRole('button', { name: 'Choose Star Trek 1 at TMDB', exact: true }).click();
	await expect(dialog.getByText('The crew of the Enterprise meets a probe.')).toBeVisible();
	await dialog.getByRole('button', { name: 'Back to the results' }).click();

	await expect(
		dialog.getByRole('button', { name: 'Choose Star Trek 2 at TMDB', exact: true })
	).toBeVisible();
});

test('the arrow keys move from the search box through the results', async ({ page, request }) => {
	const dialog = await openDialog(page, request);
	await dialog
		.getByLabel(/Search/)
		.first()
		.focus();

	await page.keyboard.press('ArrowDown');
	await expect(
		dialog.getByRole('button', { name: 'Choose Star Trek 1 at TMDB', exact: true })
	).toBeFocused();
	await page.keyboard.press('ArrowDown');
	await expect(
		dialog.getByRole('button', { name: 'Choose Star Trek 2 at TMDB', exact: true })
	).toBeFocused();
	await page.keyboard.press('ArrowUp');
	await expect(
		dialog.getByRole('button', { name: 'Choose Star Trek 1 at TMDB', exact: true })
	).toBeFocused();
});

test('a pasted ISBN is named back, and a failed search can be tried again', async ({
	page,
	request
}) => {
	const dialog = await openDialog(page, request);
	let calls = 0;
	await page.route(SOURCE_SEARCH, (route) => {
		calls++;
		return calls === 1
			? route.fulfill({
					status: 502,
					contentType: 'application/problem+json',
					json: { title: 'Bad gateway', detail: 'TMDB did not answer.', status: 502 }
				})
			: route.fulfill({ json: sourcePage([]) });
	});

	await dialog
		.getByLabel(/Search/)
		.first()
		.fill('978-0-441-17271-9');
	await dialog.getByRole('button', { name: 'Search' }).click();
	await expect(dialog.getByTestId('recognised')).toContainText('ISBN 9780441172719');
	await expect(dialog.getByRole('button', { name: 'Try again' })).toBeVisible();

	await dialog.getByRole('button', { name: 'Try again' }).click();

	await expect(dialog.getByText(/Nothing found at TMDB/)).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Try again' })).toHaveCount(0);
});

test('None of these closes the dialog without linking', async ({ page, request }) => {
	const dialog = await openDialog(page, request);
	let linked = false;
	await page.route('**/enrichment/items/*/links/*', (route) => {
		linked = true;
		return route.abort();
	});

	await dialog.getByRole('button', { name: 'None of these' }).click();

	await expect(dialog).toBeHidden();
	expect(linked).toBe(false);
});
