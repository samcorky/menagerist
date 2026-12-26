import type { APIRequestContext, Page } from '@playwright/test';
import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeItem, makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

async function join(request: APIRequestContext, from: string, to: string, type = 'related-to') {
	const made = await request.post('/api/v1/edges', {
		data: { source_id: from, target_id: to, type }
	});
	expect(made.status(), await made.text()).toBe(201);
}

async function shoot(page: Page, name: string) {
	const shots = process.env.SHOTS_DIR;
	if (!shots) return;
	// Long enough for the layout to settle, as it moves while it does.
	await page.waitForTimeout(2500);
	await page.screenshot({ path: `${shots}/${name}-desktop.png` });
	await page.emulateMedia({ colorScheme: 'dark' });
	await page.waitForTimeout(300);
	await page.screenshot({ path: `${shots}/${name}-dark.png` });
	await page.emulateMedia({ colorScheme: 'light' });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(500);
	await page.screenshot({ path: `${shots}/${name}-phone.png` });
	const canvas = page.getByTestId('connections-canvas');
	if (await canvas.isVisible()) {
		await canvas.evaluate((element) => element.scrollIntoView({ block: 'center' }));
		await page.screenshot({ path: `${shots}/${name}-phone-map.png` });
	}
	await page.setViewportSize({ width: 1280, height: 720 });
}

/** Whether anything but background is drawn on the map. */
const drawn = (page: Page) =>
	page.getByTestId('connections-canvas').evaluate((canvas: HTMLCanvasElement) => {
		const { data } = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height);
		return data.some((value, index) => index % 4 === 3 && value > 0);
	});

/** The connections map goes from an item, a step at a time (#752). */
test('explore: the connections map goes out from an item, or shows a search', async ({
	page,
	request
}) => {
	const word = `linked${Date.now()}`;
	const film = await makeItemType(request, uniqueName('Film'));
	const person = await makeItemType(request, uniqueName('Person'));
	for (const [type, icon, colour] of [
		[film, 'film', 'blue'],
		[person, 'user', 'orange']
	] as const) {
		const styled = await request.patch(`/api/v1/node-types/${type.id}`, { data: { icon, colour } });
		expect(styled.ok(), await styled.text()).toBeTruthy();
	}
	const alien = (await makeItem(request, `Alien ${word}`, film.slug)).id;
	const scott = (await makeItem(request, `Ridley Scott ${word}`, person.slug)).id;
	const runner = (await makeItem(request, `Blade Runner ${word}`, film.slug)).id;
	const hauer = (await makeItem(request, `Rutger Hauer ${word}`, person.slug)).id;
	await join(request, alien, scott);
	await join(request, runner, scott);
	await join(request, runner, hauer);

	await page.goto('/explore');
	await page.getByRole('link', { name: 'Connections map' }).click();
	// With nothing asked for, everything is there.
	await expect(page.getByRole('status').filter({ hasText: /^\d.* items · / })).toBeVisible();

	await page.getByRole('combobox', { name: 'Start from' }).click();
	await page.getByPlaceholder('Search items…').fill(`Alien ${word}`);
	await page.getByRole('option', { name: `Alien ${word}` }).click();
	const line = page.getByRole('status').filter({ hasText: 'connection' });
	await expect(line).toHaveText('2 items · 1 connection');
	await expect.poll(() => drawn(page)).toBe(true);

	await page.getByLabel('How far to go').selectOption('Up to 3 steps away');
	await expect(line).toHaveText('4 items · 3 connections');
	await expect(page).toHaveURL(new RegExp(`start=${alien}.*steps=3`));
	const key = page.getByRole('list', { name: 'Item types on the map' });
	await expect(key.getByRole('listitem').filter({ hasText: film.label })).toContainText('2');
	await shoot(page, 'connections');

	// The address holds it all, so it is there again after a reload.
	await page.reload();
	await expect(line).toHaveText('4 items · 3 connections');
	await expect(page.getByRole('combobox', { name: 'Start from' })).toContainText(`Alien ${word}`);

	// Without a start, a search shows what it finds and the connections among them.
	await page.getByRole('button', { name: 'Clear start' }).click();
	await page.getByRole('searchbox', { name: 'Search your items' }).fill(word);
	await expect(page).toHaveURL(new RegExp(`q=${word}`));
	await expect(line).toHaveText('4 items · 3 connections');

	// The search goes along to the other view, and back.
	const views = page.getByRole('navigation', { name: 'Views of Explore' });
	await views.getByRole('link', { name: 'Map', exact: true }).click();
	await expect(page).toHaveURL(new RegExp(`/explore/map\\?q=${word}`));
	await expect(page.getByRole('searchbox', { name: 'Search your items' })).toHaveValue(word);
	await views.getByRole('link', { name: 'Connections map' }).click();
	await expect(line).toHaveText('4 items · 3 connections');

	// Back to when there was a start and no search: the box follows, and the view keeps its own.
	await page.goto(`/explore/connections?start=${alien}&steps=2`);
	const search = page.getByRole('searchbox', { name: 'Search your items' });
	await search.fill('Ridley');
	await expect(line).toHaveText('2 items · 1 connection');
	await page.getByRole('button', { name: 'Clear start' }).click();
	await search.fill(word);
	await expect(line).toHaveText('4 items · 3 connections');
	await page.goBack();
	await expect(search).toHaveValue('Ridley');
	await views.getByRole('link', { name: 'Connections map' }).click();
	await expect(page).toHaveURL(new RegExp(`start=${alien}&steps=2`));
});

/** What an item is joined to is read from its side, on the picture and in the list. */
test('explore: an item on the connections map is found, read and started from', async ({
	page,
	request
}) => {
	const word = `picked${Date.now()}`;
	const film = (await makeItem(request, `Alien ${word}`)).id;
	const person = (await makeItem(request, `Ridley ${word}`)).id;
	const other = (await makeItem(request, `Legend ${word}`)).id;
	await join(request, film, person, 'directed-by');
	await join(request, other, person, 'directed-by');

	await page.goto(`/items/${film}`);
	await page.getByRole('link', { name: 'See on the map' }).click();
	const line = page.getByRole('status').filter({ hasText: 'connection' });
	await expect(line).toHaveText('2 items · 1 connection');

	await page.getByRole('combobox', { name: 'Find on the map' }).click();
	await page.getByRole('option', { name: `Ridley ${word}` }).click();
	const card = page.getByRole('region', { name: `Ridley ${word} on the map` });
	await expect(card).toContainText('2 connections, 1 shown here');
	await expect(card).toContainText('Directed By (other way round)');
	await expect(card.getByRole('link', { name: `Alien ${word}` })).toBeVisible();
	await shoot(page, 'picked');

	// Found, it is in the middle: a tap beside it lets go, and one on it picks it again.
	const canvas = page.getByTestId('connections-canvas');
	// Measured once the layout is still, and the window has its size back.
	await page.waitForTimeout(1500);
	const box = (await canvas.boundingBox())!;
	const middle = { x: box.width / 2, y: box.height / 2 };
	await canvas.click({ position: { x: box.width / 2, y: box.height - 8 } });
	await expect(card).toHaveCount(0);
	await page.getByRole('combobox', { name: 'Find on the map' }).click();
	await page.getByRole('option', { name: `Ridley ${word}` }).click();
	await expect(card).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(card).toHaveCount(0);
	await canvas.click({ position: middle });
	await expect(card).toBeVisible();
	await page.keyboard.press('Escape');

	// On a phone the card takes the lower half, so what is found is in the middle of the rest.
	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(500);
	await page.getByRole('combobox', { name: 'Find on the map' }).click();
	await page.getByRole('option', { name: `Ridley ${word}` }).click();
	await expect(card).toBeVisible();
	const small = (await canvas.boundingBox())!;
	const above = { x: small.width / 2, y: small.height / 4 };
	const top = (await card.boundingBox())!.y - small.y;
	expect(above.y).toBeLessThan(top);
	if (process.env.SHOTS_DIR) {
		await canvas.evaluate((element) => element.scrollIntoView({ block: 'center' }));
		await page.waitForTimeout(500);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/found-phone.png` });
	}
	await card.getByRole('button', { name: 'Close' }).click();
	await expect(card).toHaveCount(0);
	await expect(page.getByRole('combobox', { name: 'Find on the map' })).toBeFocused();
	await canvas.click({ position: above });
	await expect(card).toBeVisible();
	await page.setViewportSize({ width: 1280, height: 720 });

	// Moved away, it is found again though it is still picked, and is where it was after the list.
	const view = () =>
		canvas.evaluate((element) => {
			const { k, x, y } = (element as unknown as { __zoom: Record<'k' | 'x' | 'y', number> })
				.__zoom;
			return [k, x, y].map(Math.round);
		});
	await page.waitForTimeout(500);
	const find = async () => {
		await page.getByRole('combobox', { name: 'Find on the map' }).click();
		await page.getByRole('option', { name: `Ridley ${word}` }).click();
	};
	await find();
	const found = await view();
	const wide = (await canvas.boundingBox())!;
	await page.mouse.move(wide.x + wide.width / 2, wide.y + wide.height - 20);
	await page.mouse.down();
	await page.mouse.move(wide.x + wide.width / 2 + 150, wide.y + wide.height - 60, { steps: 5 });
	await page.mouse.up();
	await expect(card).toBeVisible();
	const moved = await view();
	expect(moved).not.toEqual(found);
	await page.getByRole('button', { name: 'List', exact: true }).click();
	await expect(canvas).toBeHidden();
	await page.getByRole('button', { name: 'Picture' }).click();
	await expect(canvas).toBeVisible();
	await page.waitForTimeout(300);
	expect(await view()).toEqual(moved);
	await find();
	await expect.poll(view).toEqual(found);

	// Beside the card, not behind it, where the map is only a little wider than a phone.
	await page.setViewportSize({ width: 950, height: 720 });
	await page.waitForTimeout(500);
	await find();
	const beside = (await canvas.boundingBox())!;
	const cover = (await card.boundingBox())!;
	const spot = { x: Math.max(beside.width / 2, 400), y: beside.height / 2 };
	expect(beside.x + spot.x).toBeGreaterThan(cover.x + cover.width);
	await page.keyboard.press('Escape');
	await canvas.click({ position: spot });
	await expect(card).toBeVisible();
	await page.setViewportSize({ width: 1280, height: 720 });

	await card.getByRole('button', { name: 'Start from here' }).click();
	await expect(line).toHaveText('3 items · 2 connections');
	await expect(page).toHaveURL(new RegExp(`start=${person}`));

	// The same in words, opening on the start.
	await page.getByRole('button', { name: 'List', exact: true }).click();
	const list = page.getByRole('list', { name: 'Items on the map' });
	await expect(list.getByRole('button', { name: `Connections of Ridley ${word}` })).toHaveAttribute(
		'aria-expanded',
		'true'
	);
	await expect(list.getByText('Directed By (other way round)')).toBeVisible();
	await list.getByRole('button', { name: `Connections of Legend ${word}` }).press('Enter');
	await expect(list.getByText('Directed By', { exact: true })).toBeVisible();
	await shoot(page, 'list');
	await list.getByRole('button', { name: `Start from Legend ${word}` }).click();
	await expect(line).toHaveText('2 items · 1 connection');
	await expect(list.getByRole('link', { name: `Legend ${word}` }).first()).toBeFocused();
	await expect(page).toHaveURL(new RegExp(`start=${other}.*view=list|view=list.*start=${other}`));
});

test('explore: how the connections map is drawn is chosen, and remembered', async ({
	page,
	request
}) => {
	const word = `drawn${Date.now()}`;
	const film = await makeItemType(request, uniqueName('Film'));
	const person = await makeItemType(request, uniqueName('Person'));
	for (const [type, icon, colour] of [
		[film, 'film', 'blue'],
		[person, 'user', 'orange']
	] as const) {
		const styled = await request.patch(`/api/v1/node-types/${type.id}`, { data: { icon, colour } });
		expect(styled.ok(), await styled.text()).toBeTruthy();
	}
	const people: string[] = [];
	for (const name of ['Scott', 'Weaver', 'Ford']) {
		people.push((await makeItem(request, `${name} ${word}`, person.slug)).id);
	}
	for (const [name, ...by] of [
		['Alien', 0, 1],
		['Blade Runner', 0, 2],
		['Gladiator', 0],
		['Legend', 0]
	] as const) {
		const id = (await makeItem(request, `${name} ${word}`, film.slug)).id;
		for (const index of by) await join(request, id, people[index], 'directed-by');
	}
	await makeItem(request, `Alone ${word}`, film.slug);

	await page.goto(`/explore/connections?q=${word}`);
	const line = page.getByRole('status').filter({ hasText: 'connection' });
	await expect(line).toHaveText('8 items · 6 connections');
	const picture = () =>
		page
			.getByTestId('connections-canvas')
			.evaluate((canvas: HTMLCanvasElement) => canvas.toDataURL());
	await page.waitForTimeout(2500);
	await shoot(page, 'plain');

	// Each choice draws it differently, and nothing else does once it is still.
	await page.getByRole('button', { name: 'Display' }).click();
	const panel = page.getByRole('dialog', { name: 'Display' });
	await page.waitForTimeout(1500);
	let last = await picture();
	await page.waitForTimeout(500);
	expect(await picture()).toBe(last);
	for (const name of ['Colour by item type', 'Arrows', 'Icons', 'Bigger with more connections']) {
		await panel.getByRole('checkbox', { name }).click();
		await page.waitForTimeout(1500);
		const next = await picture();
		expect(next, name).not.toBe(last);
		last = next;
	}
	await panel.getByRole('combobox', { name: 'Names' }).selectOption('picked');
	await expect.poll(picture).not.toBe(last);
	await panel.getByRole('slider', { name: 'Spacing' }).fill('2');
	await panel.getByRole('checkbox', { name: 'Items with no connections here' }).click();
	await expect(line).toHaveText('7 items · 6 connections · 1 on their own hidden');

	await page.reload();
	await expect(line).toHaveText('7 items · 6 connections · 1 on their own hidden');
	// Looks only: the list still has them all.
	await page.getByRole('button', { name: 'List', exact: true }).click();
	await expect(line).toHaveText('8 items · 6 connections');
	await expect(page.getByRole('link', { name: `Alone ${word}` })).toBeVisible();
	await page.getByRole('button', { name: 'Picture' }).click();
	await page.getByRole('button', { name: 'Display' }).click();
	await expect(panel.getByRole('checkbox', { name: 'Icons' })).toBeChecked();
	await expect(panel.getByRole('checkbox', { name: 'Arrows' })).toBeChecked();
	await expect(panel.getByRole('slider', { name: 'Spacing' })).toHaveValue('2');
	await panel.getByRole('button', { name: 'Reset' }).press('Enter');
	await expect(panel.getByRole('button', { name: 'Reset' })).toBeFocused();
	await expect(line).toHaveText('8 items · 6 connections');
	await expect(panel.getByRole('checkbox', { name: 'Icons' })).not.toBeChecked();
	await expect(panel.getByRole('checkbox', { name: 'Arrows' })).not.toBeChecked();
	await panel.getByRole('checkbox', { name: 'Icons' }).click();
	if (process.env.SHOTS_DIR) {
		await page.waitForTimeout(1500);
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/panel-desktop.png` });
	}
	await page.keyboard.press('Escape');
	await shoot(page, 'icons');
});

test('explore: an item that has gone says so on the connections map', async ({ page }) => {
	await page.goto('/explore/connections?start=01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e10');
	await expect(page.getByRole('alert')).toContainText('That item no longer exists');
});

/** 500 items on a slow phone: the page must keep answering while they are laid out. */
test('explore: a full connections map does not hold the page up', async ({ page, request }) => {
	const total = 500;
	const word = `crowd${Date.now()}`;
	const items = Array.from({ length: total }, (_, n) => ({
		id: `01978c3e-2b8b-7c3a-9c2e-${String(n).padStart(12, '0')}`,
		name: `${word} ${n}`,
		type: null,
		steps: n === 0 ? 0 : 1,
		connections: 3
	}));
	const connections = items.flatMap((item, n) =>
		[Math.floor(n / 3), (n * 7) % total]
			.filter((other) => other !== n)
			.map((other, k) => ({
				id: `01978c3e-2b8b-7c3a-9c2f-${String(n * 2 + k).padStart(12, '0')}`,
				source_id: item.id,
				target_id: items[other].id,
				type: 'related-to'
			}))
	);
	await page.route('**/api/v1/nodes/connections', (route) =>
		route.fulfill({ json: { items, connections, truncated: true, warnings: [] } })
	);
	// The most there is to draw, with a count of the icons: only they are drawn from a path.
	await page.addInitScript(() => {
		localStorage.setItem(
			'menagerist:connections-map-display',
			JSON.stringify({ icons: true, size: 2, names: 'always' })
		);
		const counted = window as unknown as { icons: number };
		counted.icons = 0;
		const stroke = CanvasRenderingContext2D.prototype.stroke;
		CanvasRenderingContext2D.prototype.stroke = function (...given: [] | [Path2D]) {
			if (given[0]) counted.icons += 1;
			return stroke.apply(this, given as [Path2D]);
		};
	});
	const start = (await makeItem(request, word)).id;
	const cdp = await page.context().newCDPSession(page);
	await cdp.send('Emulation.setCPUThrottlingRate', { rate: 6 });
	await page.goto(`/explore/connections?start=${start}`);
	await expect(page.getByRole('status').filter({ hasText: '500 items' })).toBeVisible();
	// Near enough for every dot to have its icon, which from afar they do without.
	for (let n = 0; n < 4; n++) await page.getByRole('button', { name: 'Zoom in' }).click();
	const icons = () => page.evaluate(() => (window as unknown as { icons: number }).icons);
	const before = await icons();
	const frames = await page.evaluate(
		() =>
			new Promise<number[]>((done) => {
				const gaps: number[] = [];
				let last = performance.now();
				function beat(now: number) {
					gaps.push(now - last);
					last = now;
					if (gaps.length < 60) requestAnimationFrame(beat);
					else done(gaps);
				}
				requestAnimationFrame(beat);
			})
	);
	const sorted = [...frames].sort((a, b) => a - b);
	const drawn = (await icons()) - before;
	expect(drawn).toBeGreaterThan(10 * total);
	// Generous, as a CI runner is slow too: laid out in one go, a frame would take many seconds.
	expect(sorted[30]).toBeLessThan(400);
	expect(sorted[59]).toBeLessThan(1500);
	await cdp.send('Emulation.setCPUThrottlingRate', { rate: 1 });
	await expect(page.getByText('the furthest are left out')).toBeVisible();
	await shoot(page, 'crowd');
});
