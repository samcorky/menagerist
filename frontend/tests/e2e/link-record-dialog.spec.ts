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
	image_url: null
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
	await expect(page.getByRole('button', { name: /Star Trek 1 / })).toBeVisible();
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
		await expect(dialog.getByRole('button', { name: /Star Trek 15 / })).toBeInViewport();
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
