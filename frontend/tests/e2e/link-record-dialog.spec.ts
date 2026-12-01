import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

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

async function openDialog(page: Page, request: Parameters<typeof makeItemType>[0]) {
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
					search_hint: null
				}
			]
		})
	);
	await page.route('**/enrichment/items/*/search', (route) => route.fulfill({ json: results }));
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: /Link to a record at TMDB/ }).click();
	await expect(page.getByRole('button', { name: 'Link Star Trek 1', exact: true })).toBeVisible();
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
			dialog.getByRole('button', { name: 'Link Star Trek 15', exact: true })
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
