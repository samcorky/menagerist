import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { GROUP_CAPS } from '../../src/lib/palette-search';
import {
	asUser,
	createUserViaApi,
	failCollectionSearch,
	openSearch,
	ownedData,
	removeExamplePacks,
	searchField,
	searchPopup,
	uniqueName
} from './helpers';

/** The global search popup: opened by `/` or the header button, driven from the keyboard. */
const { makeItem, makeItemType, makeCollection, addToCollection, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	await removeExamplePacks(request);
});

const popup = searchPopup;
const HINT =
	/Type to search items, collections, item types, saved fields, saved views, example packs/;
const input = (page: Page) => popup(page).getByPlaceholder('Search everything…');

/** The collection page shows its slug in the address. */
async function collectionSlug(request: APIRequestContext, id: string) {
	const res = await request.get(`/api/v1/collections/${id}`);
	expect(res.ok()).toBe(true);
	return ((await res.json()) as { slug: string }).slug;
}

async function openWithSlash(page: Page, path = '/') {
	await page.goto(path);
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await page.keyboard.press('/');
	await expect(popup(page)).toBeVisible();
}

test('an item found by text on a connection says which connection held it', async ({
	page,
	request
}) => {
	const label = uniqueName('Bought from');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			reverse_label: 'Sold to',
			directional: true,
			attributes_schema: {
				type: 'object',
				properties: { note: { type: 'string', title: 'Note' } }
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const edgeType = (await created.json()) as { id: string; slug: string };
	const poster = await makeItem(request, uniqueName('Poster'));
	const shop = await makeItem(request, uniqueName('Corner shop'));
	const word = uniqueName('Signedcopy').replace(/[^a-z0-9]/gi, '');
	const edge = await request.post('/api/v1/edges', {
		data: {
			source_id: poster.id,
			target_id: shop.id,
			type: edgeType.slug,
			attributes: { note: word }
		}
	});
	expect(edge.status(), await edge.text()).toBe(201);
	const edgeId = ((await edge.json()) as { id: string }).id;

	try {
		await openWithSlash(page);
		await input(page).fill(word);
		const row = popup(page).getByRole('option', { name: new RegExp(`^${poster.name}`) });
		await expect(row).toContainText(`Connection to ${shop.name}: ${word}`);
		await expect(
			popup(page).getByRole('option', { name: new RegExp(`^${shop.name}`) })
		).toContainText(`Connection to ${poster.name}: ${word}`);
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/search-connection.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		if (shots) await page.screenshot({ path: `${shots}/search-connection-phone.png` });
	} finally {
		await request.delete(`/api/v1/edges/${edgeId}`);
		await request.delete(`/api/v1/edge-types/${edgeType.id}`);
	}
});

test('/ opens the popup with the input focused and a hint', async ({ page }) => {
	await openWithSlash(page);
	await expect(input(page)).toBeFocused();
	await expect(popup(page).getByText(HINT)).toBeVisible();
});

test('typing finds an item with its type, and Enter opens it', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Gadget kind'));
	const item = await makeItem(request, uniqueName('Searchable gizmo'), type.slug);

	await openWithSlash(page);
	await input(page).fill(item.name);
	const row = popup(page).getByRole('option', { name: new RegExp(item.name) });
	await expect(row).toBeVisible();
	await expect(row).toContainText(type.label);

	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}$`));
	await expect(popup(page)).toBeHidden();
	// Navigating away leaves focus on the body, not on the header button.
	await expect(page.locator('body')).toBeFocused();
});

test('arrow keys move the highlight and Enter opens the second result', async ({
	page,
	request
}) => {
	const prefix = uniqueName('Arrow pair');
	const first = await makeItem(request, `${prefix} A`);
	const second = await makeItem(request, `${prefix} B`);

	await openWithSlash(page);
	await input(page).fill(prefix);
	const rowA = popup(page).getByRole('option', { name: new RegExp(`${prefix} A`) });
	const rowB = popup(page).getByRole('option', { name: new RegExp(`${prefix} B`) });
	await expect(rowA).toBeVisible();
	await expect(rowB).toBeVisible();
	// Pages, collections and types add rows; only compare the two item rows' positions.
	const rows = await popup(page).getByRole('option').allInnerTexts();
	const order =
		rows.findIndex((t) => t.startsWith(`${prefix} A`)) <
		rows.findIndex((t) => t.startsWith(`${prefix} B`));
	const [top, bottom, bottomItem] = order ? [rowA, rowB, second] : [rowB, rowA, first];

	await expect(top).toHaveAttribute('aria-selected', 'true');
	await page.keyboard.press('ArrowDown');
	await expect(bottom).toHaveAttribute('aria-selected', 'true');
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(new RegExp(`/items/${bottomItem.id}$`));
});

test('a query with no match shows the empty state', async ({ page }) => {
	const query = `zzz-nothing-${Date.now()}`;
	await openWithSlash(page);
	await input(page).fill(query);
	// The text is also in a screen-reader status region, so target the visible copy.
	await expect(popup(page).getByRole('status')).toHaveText(`Nothing found for "${query}"`);
	await expect(popup(page).locator('[aria-hidden="true"]', { hasText: query })).toBeVisible();
});

test('See all results opens the items page with the search pre-filled', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Everything match'));

	await openWithSlash(page);
	await input(page).fill(item.name);
	// The items page drops ?q= again as soon as it has read it, so watch for it before clicking
	// rather than polling a URL that is only briefly there.
	const withQuery = page.waitForURL(/\/items\?q=/);
	await popup(page).getByRole('option', { name: 'See all results in Items' }).click();
	await withQuery;
	await expect(page.getByPlaceholder('Search your items…')).toHaveValue(item.name);
	await expect(page.getByRole('link', { name: item.name }).first()).toBeVisible();
});

test('Esc closes the popup and returns focus to where it was', async ({ page }) => {
	await page.goto('/');
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	const before = page.getByRole('link', { name: 'Items', exact: true }).first();
	await before.focus();
	await page.keyboard.press('/');
	await expect(popup(page)).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(popup(page)).toBeHidden();
	await expect(before).toBeFocused();
});

test('the top-bar search field opens the hint when clicked', async ({ page }) => {
	await page.goto('/');
	const box = await searchField(page).boundingBox();
	expect(box!.y).toBeLessThan(60);
	expect(box!.width).toBeGreaterThan(300);
	await searchField(page).click();
	await expect(popup(page)).toBeVisible();
	await expect(input(page)).toBeFocused();
	await expect(popup(page).getByText(HINT)).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(popup(page)).toBeHidden();
});

test('Escape clears what was typed first, then closes', async ({ page }) => {
	await openWithSlash(page);
	await input(page).fill('abc');
	await page.keyboard.press('Escape');
	await expect(input(page)).toHaveValue('');
	await expect(popup(page)).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(popup(page)).toBeHidden();
});

test('clicking outside the field closes the results', async ({ page }) => {
	await openWithSlash(page);
	await input(page).fill('abc');
	await expect(popup(page)).toBeVisible();
	await page.locator('main').click({ position: { x: 10, y: 400 } });
	await expect(popup(page)).toBeHidden();
});

test('clicking outside keeps what was typed, and focusing the field brings the results back', async ({
	page
}) => {
	await openWithSlash(page);
	await input(page).fill('abc');
	await expect(popup(page)).toBeVisible();

	await page.locator('main').click({ position: { x: 10, y: 400 } });
	await expect(popup(page)).toBeHidden();
	await expect(searchField(page)).toHaveValue('abc');

	await searchField(page).focus();
	await expect(popup(page)).toBeVisible();
	await expect(searchField(page)).toHaveValue('abc');
});

test('the clear button empties the field and leaves the person typing in it', async ({ page }) => {
	await openWithSlash(page);
	const clear = page.getByRole('button', { name: 'Clear search' });
	await expect(clear).toBeHidden();
	await input(page).fill('abc');

	await clear.click();
	await expect(searchField(page)).toHaveValue('');
	await expect(searchField(page)).toBeFocused();
	await expect(clear).toBeHidden();
});

test('example items carry the Example badge in results', async ({ page, request }) => {
	const res = await request.put('/api/v1/examples/recipes/installation');
	expect(res.ok()).toBeTruthy();

	await openWithSlash(page);
	await input(page).fill('Mature cheddar');
	const row = popup(page).getByRole('option', { name: /^Mature cheddar/ });
	await expect(row).toBeVisible();
	await expect(row.getByText('Example', { exact: true })).toBeVisible();
});

test('n still opens quick capture, and / typed in the input is a character', async ({ page }) => {
	await openWithSlash(page);
	await input(page).pressSequentially('a/b');
	await expect(input(page)).toHaveValue('a/b');
	await expect(popup(page)).toBeVisible();
	// The first Escape clears the text, the second closes the results.
	await page.keyboard.press('Escape');
	await page.keyboard.press('Escape');
	await expect(popup(page)).toBeHidden();

	await page.keyboard.press('n');
	await expect(page.getByRole('dialog', { name: 'Quick capture' })).toBeVisible();
});

// Grouped results: items, collections, item types and pages.

const row = (page: Page, text: string | RegExp) => popup(page).getByRole('option', { name: text });

test('a shared word shows Items, Collections and Item types in that order', async ({
	page,
	request
}) => {
	const token = uniqueName('Sharedword');
	const type = await makeItemType(request, `${token} kind`);
	const item = await makeItem(request, `${token} item`);
	const collection = await makeCollection(request, `${token} set`);

	await openWithSlash(page);
	await input(page).fill(token);
	await expect(row(page, new RegExp(collection.name))).toBeVisible();
	await expect(row(page, new RegExp(type.label))).toBeVisible();
	await expect(row(page, new RegExp(item.name))).toBeVisible();

	for (const heading of ['Items', 'Collections', 'Item types']) {
		await expect(popup(page).getByText(heading, { exact: true })).toBeVisible();
	}
	const texts = await popup(page).getByRole('option').allInnerTexts();
	const at = (needle: string) => texts.findIndex((t) => t.includes(needle));
	expect(at(item.name)).toBeGreaterThanOrEqual(0);
	expect(at(item.name)).toBeLessThan(at(collection.name));
	expect(at(collection.name)).toBeLessThan(at(type.label));
});

test('choosing an item, a collection and an item type each lands in the right place', async ({
	page,
	request
}) => {
	const token = uniqueName('Landword');
	const type = await makeItemType(request, `${token} kind`);
	const item = await makeItem(request, `${token} item`);
	const typed = await makeItem(request, uniqueName('Typed landing'), type.slug);
	const collection = await makeCollection(request, `${token} set`);

	await openWithSlash(page);
	await input(page).fill(token);
	await row(page, new RegExp(item.name)).click();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}$`));

	await openWithSlash(page);
	await input(page).fill(token);
	await row(page, new RegExp(collection.name)).click();
	await expect(page).toHaveURL(
		new RegExp(`/collections/${await collectionSlug(request, collection.id)}$`)
	);
	await expect(page.getByRole('heading', { name: collection.name, level: 1 })).toBeVisible();

	await openWithSlash(page);
	await input(page).fill(token);
	await row(page, new RegExp(`${type.label}.*Item type`)).click();
	await expect(page).toHaveURL(new RegExp(`/items\\?type=${type.slug}`));
	await expect(page.getByRole('link', { name: typed.name }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: item.name })).toHaveCount(0);
});

test('searching Settings lists the Pages group and Enter goes there', async ({ page }) => {
	await openWithSlash(page);
	await input(page).fill('Settings');
	await expect(popup(page).getByText('Pages', { exact: true })).toBeVisible();
	const settings = popup(page).locator('[role="option"][data-value="page:/settings"]');
	await expect(settings).toBeVisible();
	await expect(settings).toHaveAttribute('aria-selected', 'true');
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/settings$/);
});

test('a failing collections source keeps Items usable and recovers on retry', async ({
	page,
	request
}) => {
	const token = uniqueName('Failword');
	const item = await makeItem(request, `${token} item`);
	const collection = await makeCollection(request, `${token} set`);

	await openWithSlash(page);
	const unfail = await failCollectionSearch(page);
	await input(page).fill(token);

	const retry = popup(page).getByRole('button', { name: 'Try searching collections again' });
	await expect(popup(page).getByText("Couldn't search collections")).toBeVisible();
	await expect(retry).toBeVisible();
	await expect(row(page, new RegExp(item.name))).toBeVisible();
	await expect(row(page, new RegExp(item.name))).not.toHaveAttribute('aria-disabled', 'true');

	await unfail();
	await retry.click();
	await expect(row(page, new RegExp(collection.name))).toBeVisible();
	await expect(retry).toHaveCount(0);
});

test('Enter on Try again retries without opening another row', async ({ page, request }) => {
	const token = uniqueName('Keyword');
	await makeItem(request, `${token} item`);
	const collection = await makeCollection(request, `${token} set`);

	await openWithSlash(page);
	const unfail = await failCollectionSearch(page);
	await input(page).fill(token);
	const retry = popup(page).getByRole('button', { name: 'Try searching collections again' });
	await expect(retry).toBeVisible();

	await unfail();
	for (let i = 0; i < 6 && !(await retry.evaluate((el) => el === document.activeElement)); i++) {
		await page.keyboard.press('Tab');
	}
	await expect(retry).toBeFocused();
	await page.keyboard.press('Enter');

	await expect(row(page, new RegExp(collection.name))).toBeVisible();
	await expect(popup(page)).toBeVisible();
	await expect(page).toHaveURL(/\/$/);
});

test('a failed row is not actionable while the query is being retyped', async ({
	page,
	request
}) => {
	const token = uniqueName('Busyword');
	await makeCollection(request, `${token} set`);

	await openWithSlash(page);
	await failCollectionSearch(page);
	await input(page).fill(token);
	const retry = popup(page).getByRole('button', { name: 'Try searching collections again' });
	await expect(retry).toBeVisible();
	await expect(retry).toHaveAttribute('aria-disabled', 'false');

	await input(page).pressSequentially('x');
	await expect(retry).toHaveAttribute('aria-disabled', 'true');
	await expect(popup(page)).toBeVisible();
	await expect(page).toHaveURL(/\/$/);
});

test('Enter right after refining the query falls through to See all', async ({ page, request }) => {
	const token = uniqueName('Refineword');
	const item = await makeItem(request, `${token} item`);

	await openWithSlash(page);
	await input(page).fill(item.name);
	await expect(row(page, new RegExp(item.name))).toBeVisible();

	// The rows still on screen belong to the old query, so Enter must not open one.
	await input(page).pressSequentially('z');
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/items/);
	await expect(page.getByPlaceholder('Search your items…')).toHaveValue(`${item.name}z`);
});

// Accent-insensitive matching, in both directions.

test('the popup finds accented and unaccented items whichever way you type', async ({
	page,
	request
}) => {
	const token = uniqueName('Accentword');
	const accented = await makeItem(request, `Café ${token}`);
	const plain = await makeItem(request, `Naive ${token}`);

	await openWithSlash(page);
	await input(page).fill(`cafe ${token}`);
	await expect(row(page, new RegExp(`^Café ${token}`))).toBeVisible();

	await input(page).fill(`Naïve ${token}`);
	await expect(row(page, new RegExp(`^Naive ${token}`))).toBeVisible();
	await row(page, new RegExp(`^Naive ${token}`)).click();
	await expect(page).toHaveURL(new RegExp(`/items/${plain.id}$`));
	expect(accented.id).not.toBe(plain.id);
});

test('the popup finds an accented collection with unaccented text', async ({ page, request }) => {
	const token = uniqueName('Accentset');
	const collection = await makeCollection(request, `Crème ${token}`);

	await openWithSlash(page);
	await input(page).fill(`creme ${token}`);
	const found = row(page, new RegExp(`^Crème ${token}`));
	await expect(found).toBeVisible();
	await expect(popup(page).getByText('Collections', { exact: true })).toBeVisible();
	await found.click();
	await expect(page).toHaveURL(
		new RegExp(`/collections/${await collectionSlug(request, collection.id)}$`)
	);
});

test('the items page box also finds an accented item with unaccented text', async ({
	page,
	request
}) => {
	const token = uniqueName('Accentlist');
	const item = await makeItem(request, `Café ${token}`);

	await page.goto('/items');
	await page.getByPlaceholder('Search your items…').fill(`cafe ${token}`);
	await expect(page.getByRole('link', { name: item.name }).first()).toBeVisible();
});

test('the status region says Searching… then one final count, never a partial one', async ({
	page,
	request
}) => {
	const token = uniqueName('Livewords');
	await makeItem(request, `${token} item`);
	await makeCollection(request, `${token} set`);
	await makeItemType(request, `${token} kind`);

	await openWithSlash(page);
	const status = popup(page).getByRole('status');
	await expect(status).toHaveText('');
	// Record every distinct text the region shows from here on.
	await status.evaluate((el) => {
		const seen: string[] = [];
		(window as unknown as { __statuses: string[] }).__statuses = seen;
		new MutationObserver(() => {
			const text = (el.textContent ?? '').trim();
			if (text && seen.at(-1) !== text) seen.push(text);
		}).observe(el, { childList: true, characterData: true, subtree: true });
	});

	await input(page).fill(token);
	await expect(status).toHaveText(/^\d+ results?$/);

	const seen = await page.evaluate(
		() => (window as unknown as { __statuses: string[] }).__statuses
	);
	// Any intermediate text is the spinner message; exactly one count, and it is the last.
	expect(seen.at(-1)).toMatch(/^\d+ results?$/);
	expect(seen.slice(0, -1).every((text) => text === 'Searching…')).toBe(true);
});

test('See all collections appears when the group is full and opens the filtered page', async ({
	page,
	request
}) => {
	const word = uniqueName('Zebrafinch');
	for (let i = 0; i <= GROUP_CAPS.collections; i++) {
		await makeCollection(request, `${word} ${i}`);
	}

	await openWithSlash(page);
	await input(page).fill(word);
	const row = popup(page).getByRole('option', { name: 'See all collections' });
	await expect(row).toBeVisible();
	await expect(popup(page).getByRole('option', { name: new RegExp(word) })).toHaveCount(
		GROUP_CAPS.collections
	);

	// Last row in the Collections group, reachable by keyboard once the highlight has settled
	await expect(popup(page).getByRole('option').first()).toHaveAttribute('aria-selected', 'true');
	for (let i = 0; i < GROUP_CAPS.collections; i++) await page.keyboard.press('ArrowDown');
	await expect(row).toHaveAttribute('aria-selected', 'true');
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(/\/collections(\?q=|$)/);
	await expect(popup(page)).toBeHidden();
	await expect(page.getByPlaceholder('Search your collections…')).toHaveValue(word);
	await expect(page.getByRole('link', { name: new RegExp(`${word} \\d`) })).toHaveCount(
		GROUP_CAPS.collections + 1
	);
});

test('a group below its cap has no See all collections row', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Lonely collection'));

	await openWithSlash(page);
	await input(page).fill(collection.name);
	await expect(
		popup(page).getByRole('option', { name: new RegExp(collection.name) })
	).toBeVisible();
	await expect(popup(page).getByRole('option', { name: 'See all collections' })).toHaveCount(0);
});

test('after opening a result, typing in the same top-bar field searches again', async ({
	page,
	request
}) => {
	const first = await makeItem(request, uniqueName('Reopen first'));
	const second = await makeItem(request, uniqueName('Reopen second'));
	await page.goto('/');
	await openSearch(page);
	await searchField(page).fill(first.name);
	await page.getByRole('option', { name: new RegExp(first.name) }).click();
	await expect(page).toHaveURL(new RegExp(`/items/${first.id}$`));

	// The mouse never left the field, so it still has focus; typing must bring results back.
	await searchField(page).focus();
	await searchField(page).fill(second.name);
	await expect(page.getByRole('option', { name: new RegExp(second.name) })).toBeVisible();
});

test('a setting is found, opened at its section and highlighted', async ({ page }) => {
	await openWithSlash(page);
	// Specific enough that the sources' own "Keep lookups for" settings do not crowd it out.
	await input(page).fill('backups to keep');
	const row = popup(page).locator('[role="option"][data-value="setting:backup.keep_last"]');
	await expect(row).toBeVisible();
	await row.click();
	await expect(page).toHaveURL(/\/settings\/server\?section=backup#setting-backup\.keep_last$/);
	await expect(page.locator('#setting-backup\\.keep_last')).toBeFocused();
});

test('a scheduled task is found and opened highlighted', async ({ page }) => {
	await openWithSlash(page);
	await input(page).fill('deleted items');
	const row = popup(page).locator('[role="option"][data-value^="task:"]').first();
	await expect(popup(page).getByRole('group', { name: 'Scheduled tasks' })).toBeVisible();
	await row.click();
	await expect(page).toHaveURL(/\/admin\/scheduled-tasks#job-/);
	await expect(page.locator('[id^="job-"]:focus')).toHaveCount(1);
});

test('on the admin settings page, settings come before items', async ({ page }) => {
	await openWithSlash(page, '/settings/server');
	await input(page).fill('backup');
	const first = popup(page).getByRole('listbox').getByRole('option').first();
	await expect(first).toHaveAttribute('data-value', /^setting:/);
});

test('on a collection page its items lead, ahead of the same match elsewhere', async ({
	page,
	request
}) => {
	const token = uniqueName('Shelfword');
	const outside = await makeItem(request, `${token} outside`);
	const inside = await makeItem(request, `${token} inside`);
	const collection = await makeCollection(request, uniqueName('Shelf'));
	await addToCollection(request, collection.id, [inside.id]);

	await openWithSlash(page, `/collections/${await collectionSlug(request, collection.id)}`);
	await input(page).fill(token);
	const options = popup(page).getByRole('option');
	await expect(options.first()).toContainText(inside.name);
	await expect(popup(page).getByText(outside.name)).toBeVisible();
	await expect(popup(page).getByText('In this collection', { exact: true })).toBeVisible();
});

/** A saved field made through the API; the caller removes it. */
async function makePreset(
	request: APIRequestContext,
	data: { kind: string; label: string; description?: string; definition: object }
) {
	const res = await request.post('/api/v1/presets', { data });
	expect(res.ok(), await res.text()).toBe(true);
	return (await res.json()) as { id: string };
}

test('a saved field is found by name or description, shows what it is, and opens its page', async ({
	page,
	request
}) => {
	const label = uniqueName('Grading scale');
	const word = uniqueName('Zzmint').toLowerCase();
	const list = await makePreset(request, {
		kind: 'choice_list',
		label,
		description: `Condition grades such as ${word}`,
		definition: { options: ['Mint', 'Good'] }
	});
	try {
		await openWithSlash(page);
		await input(page).fill(label);
		const group = popup(page).getByRole('group', { name: 'Saved fields' });
		await expect(group).toBeVisible();
		const row = group.locator(`[role="option"][data-value="saved-field:${list.id}"]`);
		await expect(row).toContainText(label);
		// A choice list is a "List" on the Saved fields page.
		await expect(row).toContainText('List');

		// A word only in the description finds it too, and says where it matched.
		await input(page).fill(word);
		await expect(row).toBeVisible();
		await expect(row).toContainText(word);

		await row.click();
		await expect(page).toHaveURL(/\/library\/saved-fields$/);
		await expect(popup(page)).toBeHidden();
	} finally {
		await request.delete(`/api/v1/presets/${list.id}`);
	}
});

test('an example pack is found by name and opens the Examples page', async ({ page, request }) => {
	const res = await request.get('/api/v1/examples');
	expect(res.ok()).toBe(true);
	const [pack] = (await res.json()) as { id: string; name: string }[];

	await openWithSlash(page);
	await input(page).fill(pack.name);
	const group = popup(page).getByRole('group', { name: 'Example packs' });
	await expect(group).toBeVisible();
	const row = group.locator(`[role="option"][data-value="pack:${pack.id}"]`);
	await expect(row).toContainText(pack.name);
	await row.click();
	await expect(page).toHaveURL(/\/library\/examples$/);
});

test('an administrator finds a person by name and opens the Users page', async ({
	page,
	request,
	workerBaseURL
}) => {
	const person = await createUserViaApi(request, workerBaseURL, { prefix: 'findable' });

	await openWithSlash(page);
	await input(page).fill(person.username);
	const group = popup(page).getByRole('group', { name: 'Users' });
	await expect(group).toBeVisible();
	const row = group.getByRole('option').filter({ hasText: `@${person.username}` });
	await expect(row).toContainText(person.displayName);
	await expect(row).toContainText('Member');
	await row.click();
	await expect(page).toHaveURL(/\/admin\/users$/);
});

test('a member is never shown people, nor a hint that they can be searched', async ({
	browser,
	request,
	workerBaseURL
}) => {
	const person = await createUserViaApi(request, workerBaseURL, { prefix: 'hidden' });
	const member = await createUserViaApi(request, workerBaseURL, { prefix: 'looker' });
	const { page, context } = await asUser(browser, member);

	await openWithSlash(page);
	await expect(popup(page).getByText(HINT)).toBeVisible();
	await expect(popup(page)).not.toContainText('users');
	await input(page).fill(person.username);
	// The message is also in a visually hidden live region, so look at the one on screen.
	await expect(
		popup(page).locator('p:not(.sr-only)', {
			hasText: `Nothing found for "${person.username}"`
		})
	).toBeVisible();
	await expect(popup(page).getByRole('group', { name: 'Users' })).toHaveCount(0);
	await context.close();
});
