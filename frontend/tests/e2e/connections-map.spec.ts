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
	await expect(page.getByText('Choose an item to start from')).toBeVisible();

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
	const start = (await makeItem(request, word)).id;
	const cdp = await page.context().newCDPSession(page);
	await cdp.send('Emulation.setCPUThrottlingRate', { rate: 6 });
	await page.goto(`/explore/connections?start=${start}`);
	await expect(page.getByRole('status').filter({ hasText: '500 items' })).toBeVisible();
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
	// Generous, as a CI runner is slow too: laid out in one go, a frame would take many seconds.
	expect(sorted[30]).toBeLessThan(400);
	expect(sorted[59]).toBeLessThan(1500);
	await cdp.send('Emulation.setCPUThrottlingRate', { rate: 1 });
	await expect(page.getByText('the furthest are left out')).toBeVisible();
	await shoot(page, 'crowd');
});
