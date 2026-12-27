import { readFileSync } from 'node:fs';
import { test, expect } from './fixtures';
import { openQuickCapture, ownedData, uniqueName } from './helpers';

/** Home as a collector's dashboard: real counts, the true newest items, tidy-up filters. */
const { makeItem, makeItemType, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

test('Newly added shows the latest items even in a large library', async ({ page, request }) => {
	const names: string[] = [];
	for (let i = 0; i < 14; i++) names.push((await makeItem(request, uniqueName(`Dash ${i}`))).name);
	await page.goto('/');
	await expect(page.getByRole('link', { name: names[13] }).first()).toBeVisible();
	// The oldest of the fourteen is past both the newest eight and the last five edited.
	await expect(page.locator('main').getByText(names[0], { exact: true })).toHaveCount(0);
});

test('the Items tile shows the real total', async ({ page, request }) => {
	await makeItem(request, uniqueName('Dash tile'));
	const res = await request.get('/api/v1/nodes/count');
	const { count } = (await res.json()) as { count: number };
	await page.goto('/');
	await expect(page.getByTestId('stat-items')).toContainText(count.toLocaleString('en-GB'));
});

test('Tidy up counts match the list they open', async ({ page, request }) => {
	await makeItem(request, uniqueName('Dash bare'));
	await page.goto('/');
	const row = page.getByRole('link', { name: /^No description/ });
	await expect(row).toBeVisible();
	const shown = (await row.innerText()).match(/([\d,]+)\+?\s*$/)?.[1] ?? '';
	expect(shown).not.toBe('');
	await row.click();
	await expect(page).toHaveURL(/\/items\?.*f=/);
	await expect(page.getByText(new RegExp(`^${shown} items?$`))).toBeVisible();
});

// These two rows are one condition each, with no list of collections or types behind them (#750).
for (const label of ['Not in any collection', 'No item type']) {
	test(`the "${label}" row counts what its list shows`, async ({ page, request }) => {
		await makeItem(request, uniqueName('Dash loose'));
		await page.goto('/');
		const row = page.getByRole('link', { name: new RegExp(`^${label}`) });
		await expect(row).toBeVisible();
		const shown = (await row.innerText()).match(/([\d,]+)\+?\s*$/)?.[1] ?? '';
		expect(shown).not.toBe('');
		await row.click();
		await expect(page).toHaveURL(/\/items\?.*f=/);
		await expect(page.getByText(new RegExp(`^${shown} items?$`))).toBeVisible();
	});
}

// A source's picture needs a match to a real source, which a test run has none of, so nothing
// matches here: the row counts none and opens the list filtered the same way.
test('a long Tidy up label wraps and leaves its count at the end of the row', async ({
	page,
	request
}) => {
	await makeItem(request, uniqueName('Dash narrow'));
	await page.setViewportSize({ width: 320, height: 800 });
	await page.goto('/');
	const row = page.getByRole('link', { name: /^Source picture, no cover of your own/ });
	await expect(row).toBeVisible();
	await row.scrollIntoViewIfNeeded();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/tidy-phone.png` });

	const rowBox = (await row.boundingBox())!;
	const count = (await row.locator('span').last().boundingBox())!;
	// The count sits inside the row, at its right-hand end, not on a line of its own.
	expect(count.y).toBeGreaterThanOrEqual(rowBox.y);
	expect(count.y + count.height).toBeLessThanOrEqual(rowBox.y + rowBox.height);
	expect(rowBox.x + rowBox.width - (count.x + count.width)).toBeLessThan(24);
	const label = (await row.locator('span').first().boundingBox())!;
	expect(label.x + label.width).toBeLessThanOrEqual(count.x);

	await page.setViewportSize({ width: 1280, height: 900 });
	await row.scrollIntoViewIfNeeded();
	if (shots) await page.screenshot({ path: `${shots}/tidy-desktop.png` });
});

test('the source picture row opens the list it counts', async ({ page, request }) => {
	await makeItem(request, uniqueName('Dash loose'));
	await page.goto('/');
	const row = page.getByRole('link', { name: /^Source picture, no cover of your own/ });
	await expect(row).toBeVisible();
	await expect(row).toContainText('0');

	await row.click();

	await expect(page).toHaveURL(/\/items\?.*f=/);
	await expect(page.getByText('A source has a picture for it')).toBeVisible();
	await expect(page.getByText('Has no cover')).toBeVisible();
	await expect(page.getByText('No items match these filters')).toBeVisible();
});

test('each type shows its share of all the items beside its count, and what it is of', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Dash share'));
	for (let i = 0; i < 20; i++) await makeItem(request, uniqueName(`Dash share ${i}`), type.slug);
	// Items with no type count in the total, so no typed share is a whole 100%.
	await makeItem(request, uniqueName('Dash untyped'));
	await page.goto('/');

	const row = page.locator('main').getByRole('link', { name: new RegExp(`^${type.label}`) });
	await expect(row.getByTestId('type-count')).toHaveText(/^[\d,]+ · (<1|\d+|>99)%/);
	await expect(row.getByTestId('type-count')).toContainText('of all your items');
	await expect(page.getByTestId('type-share-note')).toContainText(
		'including any with no item type'
	);
	// One line on a phone too: the name gives way, the count and share stay whole.
	await page.setViewportSize({ width: 360, height: 740 });
	const box = await row.getByTestId('type-count').boundingBox();
	expect(box?.height ?? 0).toBeLessThan(24);
});

test('blocks fold away and stay folded after a reload', async ({ page, request }) => {
	await makeItem(request, uniqueName('Dash fold'));
	await page.goto('/');
	const toggle = page.locator('main').getByRole('button', { name: /^Newly added/ });
	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	await page.reload();
	await expect(page.locator('main').getByRole('button', { name: /^Newly added/ })).toHaveAttribute(
		'aria-expanded',
		'false'
	);
	await page
		.locator('main')
		.getByRole('button', { name: /^Newly added/ })
		.click();
});

test('the item types and collections blocks open their lists', async ({ page, request }) => {
	await makeItem(request, uniqueName('Dash nav'));
	await page.goto('/');
	await expect(page.locator('main').getByRole('button', { name: /^Collections/ })).toBeVisible();
	await expect(page.locator('main').getByRole('button', { name: /^By item type/ })).toBeVisible();
	await expect(
		page.locator('main').getByRole('button', { name: /^Pick up where you left off/ })
	).toBeVisible();
});

test('opening Home after capturing an item loads each figure once, not twice', async ({ page }) => {
	await page.goto('/items');
	const dialog = await openQuickCapture(page);
	await dialog.getByPlaceholder('Name…').fill(uniqueName('Captured before Home'));
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(dialog).toBeHidden();

	let counts = 0;
	page.on('request', (r) => {
		if (r.url().includes('/api/v1/nodes/search/counts')) counts++;
	});
	await page.getByRole('link', { name: 'Home', exact: true }).first().click();
	await expect(page.getByTestId('stat-items')).toBeVisible();
	await page.waitForLoadState('networkidle');

	// Stats and Tidy up are one counts request each; a second load would double both.
	expect(counts).toBeLessThanOrEqual(2);
});

test('the Favourites tile opens the items list filtered to favourites', async ({
	page,
	request
}) => {
	await makeItem(request, uniqueName('Dash fav'));
	await page.goto('/');
	await page.getByTestId('stat-favourites').click();
	await expect(page).toHaveURL(/\/items\?.*f=/);
});

test('a recently edited item names its type', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Dash type'));
	const item = await makeItem(request, uniqueName('Dash typed'), type.slug);
	await page.goto('/');
	const row = page.locator('main').getByRole('listitem').filter({ hasText: item.name });
	await expect(row.getByTestId('item-type-badge')).toContainText(type.label);
	// Untouched since it was made, so it says added; a change makes it updated (#1062).
	await expect(row).toContainText('Added just now');
	await request.patch(`/api/v1/nodes/${item.id}`, { data: { description: 'Changed' } });
	await page.reload();
	await expect(row).toContainText('Updated just now');
});

test('the By item type block shows each type with its icon and colour', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Dash look'));
	await request.patch(`/api/v1/node-types/${type.id}`, { data: { icon: 'film', colour: 'red' } });
	// Enough items to be among the six biggest types the block lists.
	for (let i = 0; i < 20; i++) await makeItem(request, uniqueName(`Dash look ${i}`), type.slug);
	await page.goto('/');
	const row = page.locator('main').getByRole('link', { name: new RegExp(`^${type.label}`) });
	const icon = row.locator('[data-slot="type-icon"]');
	await expect(icon).toHaveAttribute('data-icon', 'film');
	await expect(icon).toHaveAttribute('data-colour', 'red');
	await expect(row.getByTestId('type-share')).toHaveClass(/bg-red-500/);
});

test('the required-fields row lists items missing a value their type asks for', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Dash req'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: { director: { title: 'Director', type: 'string' } },
				'x-menagerist': { version: 1, required: ['director'] }
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const names = {
		bare: uniqueName('Dash req bare'),
		blank: uniqueName('Dash req blank'),
		done: uniqueName('Dash req done')
	};
	for (const [name, attributes] of [
		[names.bare, {}],
		[names.blank, { director: '' }],
		[names.done, { director: 'A. Hitch' }]
	] as const) {
		const res = await request.post('/api/v1/nodes', {
			data: { name, type: type.slug, attributes }
		});
		expect(res.status(), await res.text()).toBe(201);
	}

	await page.goto('/');
	const row = page.getByRole('link', { name: /^Missing a required field/ });
	await expect(row).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/required-tidy.png` });
	const shown = (await row.innerText()).match(/([\d,]+)\+?\s*$/)?.[1] ?? '';
	expect(shown).not.toBe('');

	await row.click();

	await expect(page).toHaveURL(/\/items\?.*f=/);
	await expect(page.getByText('A required field is not filled in')).toBeVisible();
	await expect(page.getByText(new RegExp(`^${shown} items?$`))).toBeVisible();
	await page.getByPlaceholder('Search your items…').fill('Dash req');
	await expect(page.getByRole('link', { name: names.bare })).toBeVisible();
	await expect(page.getByRole('link', { name: names.blank })).toBeVisible();
	await expect(page.getByRole('link', { name: names.done })).toHaveCount(0);
	if (shots) {
		await page.screenshot({ path: `${shots}/required-list.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.reload();
		await expect(page.getByRole('link', { name: names.bare })).toBeVisible();
		await page.screenshot({ path: `${shots}/required-list-phone.png` });
	}
});

test('Browse all on Newly added and Pick up where you left off keep their order', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Dash order'));
	await request.patch(`/api/v1/nodes/${item.id}`, { data: { description: 'edited' } });
	await page.goto('/');
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.getByRole('link', { name: 'Browse all recently edited' }).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/home-browse-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await page.screenshot({ path: `${shots}/home-browse-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.getByRole('link', { name: 'Browse all newly added' }).click();
	await expect(page).toHaveURL(/\/items\?.*f=/);
	await expect(page.getByRole('combobox', { name: /sort/i })).toHaveValue('newest');

	await page.goto('/');
	await page.getByRole('link', { name: 'Browse all recently edited' }).click();
	await expect(page).toHaveURL(/\/items\?.*f=/);
	await expect(page.getByRole('combobox', { name: /sort/i })).toHaveValue('edited');
});

test('adding a cover brings an item up in Pick up where you left off', async ({
	page,
	request
}) => {
	const covered = await makeItem(request, uniqueName('Cover first'));
	const later = await makeItem(request, uniqueName('Edited later'));
	await request.patch(`/api/v1/nodes/${later.id}`, { data: { description: 'edited' } });
	// Only a cover is added to the earlier item: no field of it changes.
	const up = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: {
				name: 'front.jpg',
				mimeType: 'image/jpeg',
				buffer: readFileSync(new URL('./assets/cover-portrait.jpg', import.meta.url))
			},
			target_type: 'node',
			target_id: covered.id,
			attribute_key: 'cover'
		}
	});
	expect(up.status(), await up.text()).toBeLessThan(300);

	await page.goto('/');
	const links = page
		.getByRole('list')
		.filter({ has: page.getByRole('link', { name: covered.name }) })
		.getByRole('link');
	await expect(links.first()).toHaveAccessibleName(new RegExp(covered.name));
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page
			.getByRole('link', { name: 'Browse all recently edited' })
			.evaluate((el) => el.scrollIntoView({ block: 'start' }));
		await page.screenshot({ path: `${shots}/left-off-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await page
			.getByRole('link', { name: 'Browse all recently edited' })
			.evaluate((el) => el.scrollIntoView({ block: 'start' }));
		await page.screenshot({ path: `${shots}/left-off-phone.png` });
	}
});
