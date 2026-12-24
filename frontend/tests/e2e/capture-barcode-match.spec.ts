import { test, expect, type Page } from './fixtures';
import { chooseItemType, openQuickCapture, ownedData, uniqueName } from './helpers';

/**
 * A scan in Quick capture looks the code up at the type's sources: one record fills the name in
 * and is matched to the saved item, several are listed to choose from, and none changes
 * nothing. The sources are answered by mocks, so the test needs no outside service.
 */
const ISBN = '9780618968633';
const { makeItemType, makeItem, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

const edition = (id: string, title: string, year: string) => ({
	external_id: id,
	title,
	details: [year, 'Houghton Mifflin'],
	image_url: null,
	url: null,
	item_ids: [] as string[],
	edition_item_ids: [] as string[]
});

async function mock(page: Page, records: ReturnType<typeof edition>[]) {
	const calls = { lookup: [] as unknown[], link: [] as unknown[], enrich: 0 };
	await page.route('**/api/v1/enrichment/types/*/sources', (route) =>
		route.request().method() === 'GET'
			? route.fulfill({
					json: [
						{
							provider: 'open_library',
							provider_label: 'Open Library',
							kind: 'book',
							kind_label: 'Books',
							mapping: {},
							enabled: true,
							field_rank: {}
						}
					]
				})
			: route.continue()
	);
	await page.route('**/api/v1/enrichment/lookup', (route) => {
		calls.lookup.push(route.request().postDataJSON());
		return route.fulfill({
			json: [
				{
					provider: 'open_library',
					provider_label: 'Open Library',
					kind: 'book',
					kind_label: 'Books',
					type_ids: [],
					records,
					failure: null,
					has_more: false
				}
			]
		});
	});
	await page.route('**/api/v1/enrichment/items/*/links/open_library', (route) => {
		calls.link.push(route.request().postDataJSON());
		return route.fulfill({
			json: {
				external_id: records[0]?.external_id,
				kind: 'book',
				fetched_at: null,
				applied_at: null
			}
		});
	});
	await page.route('**/api/v1/enrichment/items/*/enrich', (route) => {
		calls.enrich += 1;
		return route.fulfill({
			json: {
				outcome: 'filled',
				linked: [],
				applied: [],
				skipped: [],
				filled_by: {},
				review: {},
				group_id: null,
				pictures: 0
			}
		});
	});
	return calls;
}

async function scan(page: Page, type: string) {
	await page.addInitScript(() => {
		navigator.mediaDevices.getUserMedia = () =>
			Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
	});
	await page.goto('/');
	const capture = await openQuickCapture(page);
	await chooseItemType(page, type);
	await capture.getByRole('button', { name: 'Scan barcode', exact: true }).click();
	const scanner = page.getByRole('dialog', { name: 'Scan barcode' });
	await scanner.getByLabel('Or type the code').fill(ISBN);
	await scanner.getByRole('button', { name: 'Use code' }).click();
	return capture;
}

test('one match fills the name in, and the saved item is matched to it', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const calls = await mock(page, [edition('OL1M', 'The Hobbit', '2012')]);

	const capture = await scan(page, type.label);

	await expect(capture.getByText('Filled from Open Library')).toBeVisible();
	await expect(capture.getByPlaceholder('Name…')).toHaveValue('The Hobbit');
	await expect
		.poll(() => calls.lookup.at(-1))
		.toMatchObject({
			text: ISBN,
			kinds: [{ provider: 'open_library', kind: 'book' }]
		});

	await capture.getByRole('button', { name: 'Save', exact: true }).click();
	await expect.poll(() => calls.link.length).toBe(1);
	expect(calls.link[0]).toEqual({ external_id: 'OL1M' });
	await expect.poll(() => calls.enrich).toBe(1);
});

test('a record already matched to an item says you may own it', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const owned = await makeItem(request, uniqueName('My Hobbit'), type.slug);
	await mock(page, [{ ...edition('OL1M', 'The Hobbit', '2012'), item_ids: [owned.id] }]);

	const capture = await scan(page, type.label);

	await expect(capture.getByText('Filled from Open Library')).toBeVisible();
	await expect(capture.getByText('You may already own this.')).toBeVisible();
	await expect(capture.getByRole('link', { name: 'Open it' })).toHaveAttribute(
		'href',
		new RegExp(`/items/${owned.id}$`)
	);
	// A warning only: the save is still there.
	await expect(capture.getByRole('button', { name: 'Save', exact: true })).toBeEnabled();
});

test('Undo takes the name back and the item is saved on its own', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const calls = await mock(page, [edition('OL1M', 'The Hobbit', '2012')]);

	const capture = await scan(page, type.label);
	await expect(capture.getByPlaceholder('Name…')).toHaveValue('The Hobbit');
	await capture.getByRole('button', { name: 'Undo' }).click();

	await expect(capture.getByPlaceholder('Name…')).toHaveValue('');
	await expect(capture.getByText('Filled from Open Library')).toHaveCount(0);
	await capture.getByPlaceholder('Name…').fill(uniqueName('Plain'));
	await capture.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(capture).toBeHidden();
	expect(calls.link).toHaveLength(0);
	expect(calls.enrich).toBe(0);
});

test('a name already typed is kept, and several matches are listed to choose from', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const calls = await mock(page, [
		edition('OL1M', 'The Hobbit', '2012'),
		edition('OL2M', 'The Hobbit', '1937')
	]);
	await page.addInitScript(() => {
		navigator.mediaDevices.getUserMedia = () =>
			Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
	});
	await page.goto('/');
	const capture = await openQuickCapture(page);
	await capture.getByPlaceholder('Name…').fill('My copy');
	await chooseItemType(page, type.label);
	await capture.getByRole('button', { name: 'Scan barcode', exact: true }).click();
	const scanner = page.getByRole('dialog', { name: 'Scan barcode' });
	await scanner.getByLabel('Or type the code').fill(ISBN);
	await scanner.getByRole('button', { name: 'Use code' }).click();

	const matches = capture.getByRole('group', { name: 'Matches' });
	await expect(matches.getByRole('button', { name: /^Use The Hobbit/ })).toHaveCount(2);
	await expect(capture.getByPlaceholder('Name…')).toHaveValue('My copy');

	await matches
		.getByRole('button', { name: /^Use The Hobbit/ })
		.nth(1)
		.click();
	await expect(capture.getByText('Matched from Open Library')).toBeVisible();
	await expect(capture.getByPlaceholder('Name…')).toHaveValue('My copy');
	await capture.getByRole('button', { name: 'Save', exact: true }).click();
	await expect.poll(() => calls.link.at(-1)).toEqual({ external_id: 'OL2M' });
});

test('a code no source knows adds no step', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const calls = await mock(page, []);

	const capture = await scan(page, type.label);

	await expect.poll(() => calls.lookup.length).toBeGreaterThan(0);
	await expect(capture.getByRole('group', { name: 'Matches' })).toHaveCount(0);
	await expect(capture.getByText(/from Open Library/)).toHaveCount(0);
	await expect(capture.getByText(ISBN)).toBeVisible();
});

/** The sources answer a typed name with one record a type of the person's takes. */
async function mockName(page: Page, typeId: string) {
	const calls = await mock(page, [edition('OL1M', 'The Hobbit', '2012')]);
	await page.route('**/api/v1/enrichment/lookup', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'open_library',
					provider_label: 'Open Library',
					kind: 'book',
					kind_label: 'Books',
					type_ids: [typeId],
					records: [edition('OL1M', 'The Hobbit', '2012')],
					failure: null,
					has_more: false
				}
			]
		})
	);
	return calls;
}

for (const place of ['Quick capture', 'the New item page'] as const) {
	test(`with no type, ${place} suggests a match and its type`, async ({ page, request }) => {
		const type = await makeItemType(request, uniqueName('Book'));
		const calls = await mockName(page, type.id);
		await page.goto(place === 'Quick capture' ? '/' : '/items/new');
		const form = place === 'Quick capture' ? await openQuickCapture(page) : page.locator('main');
		const name =
			place === 'Quick capture' ? form.getByPlaceholder('Name…') : form.getByLabel('Name');

		await name.fill('hobbit');
		const matches = form.getByRole('group', { name: 'Matches' });
		await expect(matches).toContainText(`adds as ${type.label}`);
		// Nothing is filled in until a record is picked.
		await expect(name).toHaveValue('hobbit');
		await matches.getByRole('button', { name: /^Use The Hobbit/ }).click();

		await expect(name).toHaveValue('The Hobbit');
		await expect(form.getByRole('combobox', { name: 'Item type' })).toContainText(type.label);
		await expect(form.getByText('Matched from Open Library')).toBeVisible();
		await form.getByRole('button', { name: 'Save', exact: true }).click();
		await expect.poll(() => calls.link.at(-1)).toEqual({ external_id: 'OL1M' });
	});
}
