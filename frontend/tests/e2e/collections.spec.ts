import { test, expect, type Page } from './fixtures';
import { openNav, ownedData, uniqueName } from './helpers';

/**
 * Collections: create, fill from both sides, search, remove with undo, rename and delete.
 * The database is shared, so each test only asserts on data it created and removes it through
 * the API afterwards.
 */
test.describe.configure({ mode: 'serial' });

const {
	makeCollection,
	makeItem,
	makeItemType,
	addToCollection,
	trackCollection,
	trackCollectionFromUrl,
	cleanUp
} = ownedData();

test.afterEach(({ request }) => cleanUp(request));

async function expectNoShelfCopy(page: Page) {
	await expect(page.locator('body')).not.toContainText(/shelf|shelves|Not items/i);
}

// Vite compiles each route on first visit, which can outlast the default expect timeout.
test('warms up the routes', async ({ page, request }) => {
	test.setTimeout(120_000);
	const collection = await makeCollection(request, uniqueName('Warm'));
	const item = await makeItem(request, uniqueName('Warm item'));
	for (const path of [
		'/collections',
		`/collections/${collection.id}`,
		`/items/${item.id}`,
		'/items'
	]) {
		await page.goto(path, { waitUntil: 'networkidle' });
	}
});

test('creates a collection from the Collections page and lists it with No items', async ({
	page
}) => {
	const name = uniqueName('Vinyl');

	await page.goto('/collections');
	await expect(page.getByRole('heading', { name: 'Collections', level: 1 })).toBeVisible();
	await page.getByRole('button', { name: 'New collection' }).first().click();
	const dialog = page.getByRole('dialog', { name: 'New collection' });
	await dialog.getByLabel('Name').fill(name);
	await dialog.getByRole('button', { name: /^Create/ }).click();

	// Creating lands on the new collection's page.
	await page.waitForURL(/\/collections\/(?!$)[^/]+$/);
	trackCollectionFromUrl(page);
	await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
	await expect(page.getByText('No items', { exact: true })).toBeVisible();

	await page.goto('/collections');
	const card = page.getByRole('link', { name: new RegExp(name) });
	await expect(card).toBeVisible();
	await expect(card).toContainText('No items');
	await expectNoShelfCopy(page);
});

test('adds an item from the item page and shows it on the collection page', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Films'));
	const item = await makeItem(request, uniqueName('Alien'));

	await page.goto(`/items/${item.id}`);
	// Not the empty line: another test's smart collection may match the new item.
	const card = page
		.locator('[data-slot="card"]')
		.filter({ has: page.getByRole('button', { name: 'Add to collection' }) });
	await expect(card).toBeVisible({ timeout: 20_000 });
	await card.getByRole('button', { name: 'Add to collection' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add to collection' });
	await dialog.getByRole('button', { name: collection.name }).click();
	await expect(page.getByText(`Added to ${collection.name}`)).toBeVisible();
	await expect(page.getByRole('link', { name: collection.name })).toBeVisible();

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByRole('heading', { name: collection.name, level: 1 })).toBeVisible();
	await expect(page.getByRole('link', { name: item.name }).first()).toBeVisible();
	await expect(page.getByText('1 item', { exact: true })).toBeVisible();
	await expectNoShelfCopy(page);
});

test('with only smart collections, Add to collection says why none are listed', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Poster'));
	const smart = {
		id: '00000000-0000-7000-8000-000000000a01',
		name: 'Signed posters',
		slug: 'signed-posters',
		kind: 'dynamic',
		visibility: 'private',
		item_count: 3,
		warnings: [],
		created_at: '2026-12-01T00:00:00Z',
		updated_at: '2026-12-01T00:00:00Z',
		entry_id: '00000000-0000-7000-8000-000000000a02'
	};
	// The person has a smart collection and nothing else.
	await page.route('**/api/v1/collections?*', (route) => {
		const url = new URL(route.request().url());
		if (url.searchParams.get('kind') === 'dynamic') return route.fulfill({ json: [smart] });
		// No manual collections, and the item is in none.
		return route.fulfill({ json: [] });
	});

	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Add to collection' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add to collection' });

	await expect(
		dialog.getByText(
			"You have no collections to add to yet. Smart collections choose their own items, so they aren't listed."
		)
	).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Signed posters' })).toHaveCount(0);
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		const where = test.info().project.name === 'mobile' ? 'phone' : 'desktop';
		await page.screenshot({ path: `${shots}/only-smart-${where}.png` });
	}
});

test('creates and adds from the item page', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Funko'));
	const name = uniqueName('Pops');

	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Add to collection' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add to collection' });
	await dialog.getByLabel('New collection').fill(name);
	await dialog.getByRole('button', { name: 'Create and add' }).click();
	await expect(page.getByText(`Added to ${name}`)).toBeVisible();
	const link = page.getByRole('link', { name, exact: true });
	await expect(link).toBeVisible();
	trackCollection((await link.getAttribute('href'))!.split('/').pop()!);
});

test('adds items from the collection page and marks ones already added', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Picks'));
	const first = await makeItem(request, uniqueName('Pick A'));
	const second = await makeItem(request, uniqueName('Pick B'));
	await addToCollection(request, collection.id, [first.id]);

	await page.goto(`/collections/${collection.id}`);
	await page.getByRole('button', { name: 'Add items' }).first().click();
	const dialog = page.getByRole('dialog', { name: 'Add items' });
	await dialog.getByLabel('Search your items').fill('Pick ');

	const added = dialog.getByRole('checkbox', { name: `${first.name} (already added)` });
	await expect(added).toBeDisabled();
	await expect(added).toBeChecked();
	await expect(dialog.getByText('Already added')).toHaveCount(1);

	await dialog.getByRole('checkbox', { name: `Select ${second.name}` }).check();
	await dialog.getByRole('button', { name: 'Add 1 item' }).click();

	await expect(page.getByRole('link', { name: second.name }).first()).toBeVisible();
	await expect(page.getByText('2 items', { exact: true })).toBeVisible();
});

test('searches inside a collection', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Search'));
	const apple = await makeItem(request, uniqueName('Apple'));
	const pear = await makeItem(request, uniqueName('Pear'));
	await addToCollection(request, collection.id, [apple.id, pear.id]);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByRole('link', { name: apple.name }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: pear.name }).first()).toBeVisible();

	await page.getByLabel('Search this collection').fill(apple.name);
	await expect(page.getByRole('link', { name: apple.name }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: pear.name })).toHaveCount(0);

	await page.getByLabel('Search this collection').fill('zzz-no-match-zzz');
	await expect(page.getByText('Nothing matched "zzz-no-match-zzz"')).toBeVisible();
});

test("a collection's items can be put in the order a person picks, and keep it on reload", async ({
	page,
	request
}) => {
	const word = uniqueName('Ordered').replace(/\W+/g, '');
	const collection = await makeCollection(request, `${word} set`);
	// Added out of A to Z order, so each order below starts with a different one.
	const items = [];
	for (const name of ['Bravo', 'Alpha', 'Charlie'])
		items.push(await makeItem(request, `${word} ${name}`));
	await addToCollection(
		request,
		collection.id,
		items.map((item) => item.id)
	);

	await page.goto(`/collections/${collection.id}`);
	const order = async () =>
		(await page.getByRole('link').filter({ hasText: word }).allInnerTexts()).map((text) =>
			text.split('\n')[0].replace(`${word} `, '')
		);
	const sortBy = page.getByRole('combobox', { name: 'Sort by' });

	await expect(sortBy).toHaveValue('oldest');
	await expect.poll(order).toEqual(['Bravo', 'Alpha', 'Charlie']);

	await sortBy.selectOption('name-asc');
	await expect(page).toHaveURL(/sort=name-asc/);
	await expect.poll(order).toEqual(['Alpha', 'Bravo', 'Charlie']);

	await sortBy.selectOption('newest');
	await expect.poll(order).toEqual(['Charlie', 'Alpha', 'Bravo']);

	// The order is in the address, so a reload keeps it.
	await page.reload();
	await expect(sortBy).toHaveValue('newest');
	await expect.poll(order).toEqual(['Charlie', 'Alpha', 'Bravo']);

	await sortBy.selectOption('oldest');
	await expect(page).not.toHaveURL(/sort=/);
	await expect.poll(order).toEqual(['Bravo', 'Alpha', 'Charlie']);
});

test('filters a collection by item type', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Typed'));
	const books = await makeItemType(request, uniqueName('Books'));
	const films = await makeItemType(request, uniqueName('Films'));
	const book = await makeItem(request, uniqueName('Dune'), books.slug);
	const film = await makeItem(request, uniqueName('Alien'), films.slug);
	await addToCollection(request, collection.id, [book.id, film.id]);

	await page.goto(`/collections/${collection.id}`);
	const select = page.getByLabel('Item type');
	await expect(page.getByRole('link', { name: book.name }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: film.name }).first()).toBeVisible();

	// Phones get a 44px touch target.
	if ((page.viewportSize()?.width ?? 1024) < 640) {
		const b = await select.boundingBox();
		expect(b!.height).toBeGreaterThanOrEqual(44);
	}

	// Only the types the collection holds are offered, each with its count.
	const other = await makeItemType(request, uniqueName('Games'));
	await expect(select.locator('option')).toHaveText([
		'All types',
		`${books.label} (1)`,
		`${films.label} (1)`
	]);
	await expect(select.getByRole('option', { name: new RegExp(other.label) })).toHaveCount(0);

	await select.selectOption({ label: `${books.label} (1)` });
	await expect(page.getByRole('link', { name: film.name })).toHaveCount(0);
	await expect(page.getByRole('link', { name: book.name }).first()).toBeVisible();

	await select.selectOption({ label: 'All types' });
	await expect(page.getByRole('link', { name: book.name }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: film.name }).first()).toBeVisible();

	// Removing the last item of the chosen type keeps that type selected, so it can be cleared.
	await select.selectOption({ label: `${books.label} (1)` });
	await page.getByRole('button', { name: `Remove ${book.name} from this collection` }).click();
	await expect(page.getByText('Nothing matched this type')).toBeVisible();
	await expect(select).toHaveValue(books.slug);
	await expect(page.getByTestId('empty-line')).toHaveCount(0);
	await page.getByRole('button', { name: 'Show all types' }).click();
	await expect(page.getByRole('link', { name: film.name }).first()).toBeVisible();
	await expectNoShelfCopy(page);
});

test('a removal made while a filter reloads stays removed', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Typed'));
	const books = await makeItemType(request, uniqueName('Books'));
	const films = await makeItemType(request, uniqueName('Films'));
	const book = await makeItem(request, uniqueName('Dune'), books.slug);
	const film = await makeItem(request, uniqueName('Alien'), films.slug);
	await addToCollection(request, collection.id, [book.id, film.id]);
	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByRole('link', { name: book.name }).first()).toBeVisible();

	// Hold the filter's reload, read before the removal, until the removal is done.
	let release = () => {};
	const released = new Promise<void>((resolve) => (release = resolve));
	let held = false;
	await page.route('**/api/v1/nodes?*', async (route) => {
		const url = new URL(route.request().url());
		if (held || url.searchParams.get('type') !== books.slug) return route.fallback();
		held = true;
		const stale = await route.fetch();
		await released;
		await route.fulfill({ response: stale });
	});
	await page.getByLabel('Item type').selectOption({ label: `${books.label} (1)` });
	await expect.poll(() => held).toBe(true);

	const removed = page.waitForResponse(
		(r) => r.url().endsWith('/items/remove') && r.request().postDataJSON().item_ids[0] === book.id
	);
	await page.getByRole('button', { name: `Remove ${book.name} from this collection` }).click();
	await removed;
	release();

	await expect(page.getByText('Nothing matched this type')).toBeVisible();
	await expect(page.getByRole('link', { name: book.name })).toHaveCount(0);
});

test('hides the item type filter when the collection holds one type', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('OneType'));
	const books = await makeItemType(request, uniqueName('Books'));
	await makeItemType(request, uniqueName('Films'));
	const book = await makeItem(request, uniqueName('Dune'), books.slug);
	await addToCollection(request, collection.id, [book.id]);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByRole('link', { name: book.name }).first()).toBeVisible();
	await expect(page.getByLabel('Item type')).toHaveCount(0);
});

test('removes an item from a collection, keeps the item, and undo puts it back', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Remove'));
	const item = await makeItem(request, uniqueName('Keeper'));
	await addToCollection(request, collection.id, [item.id]);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByText('1 item', { exact: true })).toBeVisible();
	await page.getByRole('button', { name: `Remove ${item.name} from this collection` }).click();
	await expect(page.getByText(`Removed from ${collection.name}`)).toBeVisible();
	await expect(page.getByTestId('empty-line')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Add items' }).first()).toBeVisible();

	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByRole('link', { name: item.name }).first()).toBeVisible();
	await expect(page.getByText('1 item', { exact: true })).toBeVisible();

	await page.getByRole('button', { name: `Remove ${item.name} from this collection` }).click();
	await expect(page.getByTestId('empty-line')).toBeVisible();
	await page.goto(`/items/${item.id}`);
	await expect(page.getByText(item.name, { exact: true }).first()).toBeVisible();
});

test('renames a collection from the edit dialog', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Old name'));
	const renamed = uniqueName('New name');

	await page.goto(`/collections/${collection.id}`);
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit collection' });
	await dialog.getByLabel('Name').fill(renamed);
	await dialog.getByRole('button', { name: 'Save' }).click();

	await expect(page.getByText('Collection saved')).toBeVisible();
	await expect(page.getByRole('heading', { name: renamed, level: 1 })).toBeVisible();
});

test('deletes a collection, keeps its items, and allows reusing the name', async ({
	page,
	request
}) => {
	const name = uniqueName('Doomed');
	const collection = await makeCollection(request, name);
	const item = await makeItem(request, uniqueName('Survivor'));
	await addToCollection(request, collection.id, [item.id]);

	await page.goto(`/collections/${collection.id}`);
	await page.getByRole('button', { name: 'Delete', exact: true }).click();
	await page
		.getByRole('dialog', { name: 'Delete this collection?' })
		.getByRole('button', { name: 'Delete', exact: true })
		.click();
	await expect(page.getByText('Collection deleted')).toBeVisible();
	await page.waitForURL(/\/collections$/);
	await expect(page.getByRole('link', { name: new RegExp(name) })).toHaveCount(0);

	const item2 = await request.get(`/api/v1/nodes/${item.id}`);
	expect(item2.ok()).toBeTruthy();

	await page.getByRole('button', { name: 'New collection' }).first().click();
	const dialog = page.getByRole('dialog', { name: 'New collection' });
	await dialog.getByLabel('Name').fill(name);
	await dialog.getByRole('button', { name: /^Create/ }).click();
	await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();

	await page.waitForURL(/\/collections\/(?!$)[^/]+$/);
	const freshId = trackCollectionFromUrl(page);
	expect(freshId).not.toBe(collection.id);
});

test('deleting an item drops the collection count', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Shrinking'));
	const a = await makeItem(request, uniqueName('Gone'));
	const b = await makeItem(request, uniqueName('Stays'));
	await addToCollection(request, collection.id, [a.id, b.id]);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByText('2 items', { exact: true })).toBeVisible();

	await page.goto(`/items/${a.id}`);
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await page.getByRole('button', { name: 'Delete', exact: true }).click();
	await page
		.getByRole('dialog', { name: 'Delete item?' })
		.getByRole('button', { name: 'Delete', exact: true })
		.click();
	await page.waitForURL(/\/items$/);

	await page.goto('/collections');
	await expect(page.getByRole('link', { name: new RegExp(collection.name) })).toContainText(
		'1 item'
	);
});

// The collection ETag covers item_count, so revalidating after an item was deleted elsewhere
// returns the lower count.
test('the collection page count drops after an item is deleted', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Shrinking page'));
	const a = await makeItem(request, uniqueName('Gone'));
	const b = await makeItem(request, uniqueName('Stays'));
	await addToCollection(request, collection.id, [a.id, b.id]);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByText('2 items', { exact: true })).toBeVisible();
	await request.delete(`/api/v1/nodes/${a.id}`);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByText('1 item', { exact: true })).toBeVisible();
});

const removeButtons = (page: Page) => page.locator('[data-remove-id]');
const removeButton = (page: Page, name: string) =>
	page.getByRole('button', { name: `Remove ${name} from this collection` });

test('removing a middle item keeps the others, moves focus to the next remove button', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Focus'));
	const items = [
		await makeItem(request, uniqueName('Focus A')),
		await makeItem(request, uniqueName('Focus B')),
		await makeItem(request, uniqueName('Focus C'))
	];
	await addToCollection(
		request,
		collection.id,
		items.map((i) => i.id)
	);

	await page.goto(`/collections/${collection.id}`);
	await expect(removeButtons(page)).toHaveCount(3);
	const order = await removeButtons(page).evaluateAll((els) =>
		els.map((e) => e.getAttribute('data-remove-id'))
	);
	const [first, middle, last] = order as string[];
	const nameOf = (id: string) => items.find((i) => i.id === id)!.name;

	await removeButton(page, nameOf(middle)).click();
	await expect(page.getByText(`Removed from ${collection.name}`)).toBeVisible();
	await expect(removeButtons(page)).toHaveCount(2);
	await expect(page.locator(`[data-remove-id="${first}"]`)).toBeVisible();
	await expect(page.locator(`[data-remove-id="${last}"]`)).toBeVisible();
	await expect(page.locator(`[data-remove-id="${middle}"]`)).toHaveCount(0);
	await expect(page.locator(`[data-remove-id="${last}"]`)).toBeFocused();

	// Removing the last one falls back to the previous item.
	await removeButton(page, nameOf(last)).click();
	await expect(removeButtons(page)).toHaveCount(1);
	await expect(page.locator(`[data-remove-id="${first}"]`)).toBeFocused();

	// Removing the only one falls back to the header Add items button.
	await removeButton(page, nameOf(first)).click();
	await expect(page.getByTestId('empty-line')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Add items' }).first()).toBeFocused();
});

test('double-clicking Remove sends one request and Undo restores the item', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Double'));
	const item = await makeItem(request, uniqueName('Double item'));
	await addToCollection(request, collection.id, [item.id]);

	let deletes = 0;
	page.on('request', (r) => {
		// The page addresses the collection by its slug, so match on the item.
		if (r.url().endsWith('/items/remove') && r.postDataJSON().item_ids[0] === item.id) {
			deletes += 1;
		}
	});

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByText('1 item', { exact: true })).toBeVisible();
	await removeButton(page, item.name).dblclick({ force: true });
	await expect(page.getByTestId('empty-line')).toBeVisible();
	await expect(page.getByText('No items', { exact: true })).toBeVisible();
	expect(deletes).toBe(1);

	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(removeButton(page, item.name)).toBeVisible();
	await expect(page.getByText('1 item', { exact: true })).toBeVisible();
});

test('clears and edits a collection description', async ({ page, request }) => {
	const description = uniqueName('About');
	const collection = await makeCollection(request, uniqueName('Described'), description);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByText(description, { exact: true })).toBeVisible();

	// A non-empty edit still works.
	const edited = uniqueName('Edited about');
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	let dialog = page.getByRole('dialog', { name: 'Edit collection' });
	await dialog.getByLabel('Description').fill(edited);
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(page.getByText('Collection saved')).toBeVisible();
	await expect(page.getByText(edited, { exact: true })).toBeVisible();
	await expect(page.getByText(description, { exact: true })).toHaveCount(0);

	// Emptying it removes the description, including after a reload.
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	dialog = page.getByRole('dialog', { name: 'Edit collection' });
	await dialog.getByLabel('Description').fill('');
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(dialog).toBeHidden();
	await expect(page.getByText(edited, { exact: true })).toHaveCount(0);

	await page.reload();
	await expect(page.getByRole('heading', { name: collection.name, level: 1 })).toBeVisible();
	await expect(page.getByText(edited, { exact: true })).toHaveCount(0);
	await expect(page.getByText(description, { exact: true })).toHaveCount(0);
});

test('a read that began before a save cannot put the old description back', async ({
	page,
	request
}) => {
	const description = uniqueName('About');
	const collection = await makeCollection(request, uniqueName('Raced'), description);
	const { slug } = (await (await request.get(`/api/v1/collections/${collection.id}`)).json()) as {
		slug: string;
	};

	// Opened by its slug, the page reads the collection again by its id once it has loaded
	// (so later versions are kept under the id). That second read is answered at once with
	// what the collection holds, and then held back before the page sees it.
	const held: (() => void)[] = [];
	await page.route(new RegExp(`/api/v1/collections/${collection.id}$`), async (route) => {
		if (route.request().method() !== 'GET') return route.continue();
		const response = await route.fetch();
		await new Promise<void>((resolve) => held.push(resolve));
		return route.fulfill({ response });
	});
	await page.goto(`/collections/${slug}`);
	await expect(page.getByText(description, { exact: true })).toBeVisible();
	await expect.poll(() => held.length).toBeGreaterThan(0);

	// The description is saved while that read is on its way.
	const edited = uniqueName('Edited about');
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit collection' });
	await dialog.getByLabel('Description').fill(edited);
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(page.getByText('Collection saved')).toBeVisible();
	await expect(page.getByText(edited, { exact: true })).toBeVisible();

	// Now the old answer lands. It was made before the save, so it must not be drawn.
	const landed = page.waitForResponse(
		(r) =>
			r.request().method() === 'GET' && r.url().endsWith(`/api/v1/collections/${collection.id}`)
	);
	for (const release of held.splice(0)) release();
	await landed;
	await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => done(null))));
	await expect(page.getByText(edited, { exact: true })).toBeVisible();
	await expect(page.getByText(description, { exact: true })).toHaveCount(0);
});

test('adding an unknown item id reports unknown or deleted items', async ({ request }) => {
	const collection = await makeCollection(request, uniqueName('Unknown'));
	const res = await request.put(`/api/v1/collections/${collection.id}/items`, {
		data: { item_ids: ['00000000-0000-7000-8000-000000000000'] }
	});
	expect(res.status()).toBe(400);
	expect(JSON.stringify(await res.json())).toContain('Unknown or deleted items');
});

test('an empty collection shows the empty state with an Add items button', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Empty'));
	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByTestId('empty-line')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Add items' })).toHaveCount(2);
	await page.getByRole('button', { name: 'Add items' }).last().click();
	await expect(page.getByRole('dialog', { name: 'Add items' })).toBeVisible();
	await expectNoShelfCopy(page);
});

test('the Collections navigation entry opens /collections', async ({ page }) => {
	await page.goto('/');
	await openNav(page, 'Collections');
	await page.waitForURL(/\/collections$/);
	await expect(page.getByRole('heading', { name: 'Collections', level: 1 })).toBeVisible();
});

test.describe('collections page search', () => {
	const box = (page: Page) => page.getByPlaceholder('Search your collections…');
	const card = (page: Page, name: string) => page.getByRole('link', { name: new RegExp(name) });

	test('filters the list as you type and shows a not-found state', async ({ page, request }) => {
		const word = uniqueName('Quokka');
		const match = await makeCollection(request, `${word} trio`);
		const other = await makeCollection(request, uniqueName('Wombat'));

		await page.goto('/collections');
		await expect(card(page, other.name)).toBeVisible();
		await box(page).fill(word);
		await expect(card(page, match.name)).toBeVisible();
		await expect(card(page, other.name)).toBeHidden();

		await box(page).fill('zzz-no-match-zzz');
		await expect(page.getByText('Nothing matched "zzz-no-match-zzz"')).toBeVisible();
		await expect(page.getByTestId('empty-line')).toBeHidden();

		// The box has its own Clear button too; this is the one in the not-found message, below it.
		await page.getByRole('button', { name: 'Clear search' }).last().click();
		await expect(box(page)).toHaveValue('');
		await expect(card(page, match.name)).toBeVisible();
		await expect(card(page, other.name)).toBeVisible();
	});

	test('?q= pre-fills the box and filters, then leaves the URL clean', async ({
		page,
		request
	}) => {
		const word = uniqueName('Pangolin');
		const match = await makeCollection(request, `${word} set`);
		const other = await makeCollection(request, uniqueName('Ocelot'));

		await page.goto(`/collections?${new URLSearchParams({ q: word })}`);
		await expect(box(page)).toHaveValue(word);
		await expect(card(page, match.name)).toBeVisible();
		await expect(card(page, other.name)).toBeHidden();
		await expect(page).toHaveURL(/\/collections$/);
	});

	test('matches accents: "cafe" finds a Café collection', async ({ page, request }) => {
		const name = uniqueName('Café');
		const collection = await makeCollection(request, name);

		await page.goto('/collections');
		await box(page).fill(name.replace('Café', 'cafe'));
		await expect(card(page, collection.name)).toBeVisible();
	});
});

test('the Collections list can be put in the order a person picks, and keeps it on reload', async ({
	page,
	request
}) => {
	const word = uniqueName('Sortable');
	// Made out of A to Z order, so each order below starts with a different one.
	for (const name of ['Bravo', 'Alpha', 'Charlie'])
		await makeCollection(request, `${word} ${name}`);

	await page.goto('/collections');
	await page.getByPlaceholder('Search your collections…').fill(word);
	const order = async () =>
		(await page.getByRole('link').filter({ hasText: word }).allInnerTexts()).map((text) =>
			text.split('\n')[0].replace(`${word} `, '')
		);
	const sortBy = page.getByRole('combobox', { name: 'Sort by' });

	await expect(sortBy).toHaveValue('oldest');
	await expect.poll(order).toEqual(['Bravo', 'Alpha', 'Charlie']);

	await sortBy.selectOption('name-asc');
	await expect(page).toHaveURL(/sort=name-asc/);
	await expect.poll(order).toEqual(['Alpha', 'Bravo', 'Charlie']);

	await sortBy.selectOption('name-desc');
	await expect.poll(order).toEqual(['Charlie', 'Bravo', 'Alpha']);

	await sortBy.selectOption('newest');
	await expect.poll(order).toEqual(['Charlie', 'Alpha', 'Bravo']);

	// The order is in the address, so a reload keeps it.
	await page.reload();
	await expect(sortBy).toHaveValue('newest');
	await page.getByPlaceholder('Search your collections…').fill(word);
	await expect.poll(order).toEqual(['Charlie', 'Alpha', 'Bravo']);

	await sortBy.selectOption('oldest');
	await expect(page).not.toHaveURL(/sort=/);
});

test('the grid or list choice is kept across reloads, and shared with the Items page', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Layout'));
	await page.goto(`/collections/${collection.id}`);
	await page.getByRole('button', { name: 'Grid view' }).click();
	await page.reload();
	await expect(page.getByRole('button', { name: 'Grid view' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);

	await page.goto('/items');
	await expect(page.getByRole('button', { name: 'Grid view' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await page.getByRole('button', { name: 'List view' }).click();
	await page.reload();
	await expect(page.getByRole('button', { name: 'List view' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
});

test('the Collections page counts each collection on it, read together', async ({
	page,
	request
}) => {
	const tag = uniqueName('Counted');
	const two = await makeCollection(request, `${tag} two`);
	const one = await makeCollection(request, `${tag} one`);
	await makeCollection(request, `${tag} none`);
	const [a, b] = [
		await makeItem(request, uniqueName('A')),
		await makeItem(request, uniqueName('B'))
	];
	await addToCollection(request, two.id, [a.id, b.id]);
	await addToCollection(request, one.id, [a.id]);

	await page.goto(`/collections?q=${encodeURIComponent(tag)}`);

	const row = (name: string) => page.getByRole('main').locator('li, tr').filter({ hasText: name });
	await expect(row(`${tag} two`)).toContainText('2 items');
	await expect(row(`${tag} one`)).toContainText('1 item');
	await expect(row(`${tag} none`)).toContainText('No items');
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		const where = test.info().project.name === 'mobile' ? 'phone' : 'desktop';
		await page.screenshot({ path: `${shots}/collection-counts-${where}.png` });
	}
});
