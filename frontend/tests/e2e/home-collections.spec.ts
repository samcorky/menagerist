import { test, expect, sessionOptions, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Any collection, manual or smart, can be shown on Home with its count and newest items. The
 * choice is the person's own setting, so it follows them to every device.
 */
const { makeCollection, makeItem, makeItemType, addToCollection, trackCollection, cleanUp } =
	ownedData();

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	// The e2e account is shared: leave Home as it was found.
	await request.delete('/api/v1/me/settings/home.collections');
});

const homeSection = (page: Page, name: string) =>
	page
		.locator('main [data-slot="collapsible"]')
		.filter({ has: page.getByRole('heading', { name, exact: true }) });

test('shows a manual collection on Home from its page, then takes it off from Home', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Shelf'));
	const item = await makeItem(request, uniqueName('Tardis'));
	await addToCollection(request, collection.id, [item.id]);

	await page.goto(`/collections/${collection.id}`);
	const toggle = page.getByRole('button', { name: 'Show on Home' });
	await expect(toggle).toHaveAttribute('aria-pressed', 'false');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-pressed', 'true');
	await expect(page.getByText('Shown on Home')).toBeVisible();

	await page.goto('/');
	const section = homeSection(page, collection.name);
	await expect(section).toBeVisible();
	await expect(section.getByRole('link', { name: /View all 1/ })).toBeVisible();
	await expect(section.getByRole('link', { name: new RegExp(item.name) })).toBeVisible();

	await section.getByRole('button', { name: `Remove ${collection.name} from Home` }).click();
	await expect(homeSection(page, collection.name)).toHaveCount(0);
	await page.reload();
	await expect(page.getByRole('heading', { name: 'Newly added' })).toBeVisible();
	await expect(homeSection(page, collection.name)).toHaveCount(0);

	await page.goto(`/collections/${collection.id}`);
	await expect(page.getByRole('button', { name: 'Show on Home' })).toHaveAttribute(
		'aria-pressed',
		'false'
	);
});

test('shows a smart collection on Home with the items its conditions match', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('Dalek'));
	const res = await request.post('/api/v1/collections', {
		data: {
			name: uniqueName('Exterminate'),
			definition: {
				v: 1,
				where: { op: 'and', children: [{ kind: 'name', op: '=', value: item.name }] },
				sort: []
			}
		}
	});
	expect(res.status()).toBe(201);
	const smart = (await res.json()) as { id: string; name: string };
	trackCollection(smart.id);

	await page.goto(`/collections/${smart.id}`);
	await page.getByRole('button', { name: 'Show on Home' }).click();
	await expect(page.getByText('Shown on Home')).toBeVisible();

	await page.goto('/');
	const section = homeSection(page, smart.name);
	await expect(section.getByRole('link', { name: /View all 1/ })).toBeVisible();
	await expect(section.getByRole('link', { name: new RegExp(item.name) })).toBeVisible();
});

test('the choice follows the person to another device', async ({
	page,
	browser,
	request,
	workerBaseURL,
	workerSession
}) => {
	const collection = await makeCollection(request, uniqueName('Shelf'));
	// Home shows sections only once there are items at all.
	const item = await makeItem(request, uniqueName('Tardis'));
	await addToCollection(request, collection.id, [item.id]);

	await page.goto(`/collections/${collection.id}`);
	await page.getByRole('button', { name: 'Show on Home' }).click();
	await expect(page.getByText('Shown on Home')).toBeVisible();

	// A separate browser context has none of this one's storage: a second device.
	const other = await browser.newContext(sessionOptions(workerBaseURL, workerSession));
	try {
		const elsewhere = await other.newPage();
		await elsewhere.goto('/');
		await expect(homeSection(elsewhere, collection.name)).toBeVisible();
	} finally {
		await other.close();
	}
});

test('offline, Show on Home cannot be used and the page says why', async ({ page, request }) => {
	const collection = await makeCollection(request, uniqueName('Shelf'));
	await page.goto(`/collections/${collection.id}`);
	const toggle = page.getByRole('button', { name: 'Show on Home' });
	await expect(toggle).toHaveAttribute('aria-pressed', 'false');

	await page.context().setOffline(true);
	await expect(page.getByText("You're offline", { exact: false }).first()).toBeVisible();
	await expect(toggle).toBeDisabled();
	await page.context().setOffline(false);
	await expect(toggle).toBeEnabled();
});

test('each collection is put on Home and taken off on its own', async ({ page, request }) => {
	const first = await makeCollection(request, uniqueName('Shelf'));
	const second = await makeCollection(request, uniqueName('Shelf'));
	const toggle = page.getByRole('button', { name: 'Show on Home' });

	await page.goto(`/collections/${first.id}`);
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-pressed', 'true');

	await page.goto(`/collections/${second.id}`);
	await expect(toggle).toHaveAttribute('aria-pressed', 'false');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-pressed', 'true');

	await page.goto(`/collections/${first.id}`);
	await expect(toggle).toHaveAttribute('aria-pressed', 'true');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-pressed', 'false');

	await page.goto(`/collections/${second.id}`);
	await expect(toggle).toHaveAttribute('aria-pressed', 'true');
});

test('shows a collection on Home with its own totals, taken over only its items', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Widget'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					price: { title: 'Price', type: 'object', 'x-menagerist': { kind: 'money' } }
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const collection = await makeCollection(request, uniqueName('Priced'));
	const inside = await makeItem(request, uniqueName('Inside'), type.slug);
	const outside = await makeItem(request, uniqueName('Outside'), type.slug);
	for (const [item, value] of [
		[inside, 7],
		[outside, 100]
	] as const) {
		const res = await request.patch(`/api/v1/nodes/${item.id}`, {
			data: { attributes: { price: { value, currency: 'XTS' } } }
		});
		expect(res.ok(), await res.text()).toBeTruthy();
	}
	await addToCollection(request, collection.id, [inside.id]);
	const shown = await request.patch('/api/v1/me/settings', {
		data: { values: { 'home.collections': [collection.id] } }
	});
	expect(shown.ok(), await shown.text()).toBeTruthy();

	await page.goto('/');

	const totals = page.getByRole('region', { name: `Totals for ${collection.name}` });
	await expect(totals).toContainText('XTS 7.00');
	await expect(totals).not.toContainText('XTS 107.00');
	await homeSection(page, collection.name).screenshot({
		path: test.info().outputPath('home-collection-totals.png')
	});
});

test('moves a collection up and down on Home, keeps focus, and remembers the order', async ({
	page,
	request
}) => {
	const first = await makeCollection(request, uniqueName('Alpha shelf'));
	const second = await makeCollection(request, uniqueName('Beta shelf'));
	const item = await makeItem(request, uniqueName('Tardis'));
	await addToCollection(request, first.id, [item.id]);
	await addToCollection(request, second.id, [item.id]);
	for (const collection of [first, second]) {
		await page.goto(`/collections/${collection.id}`);
		await page.getByRole('button', { name: 'Show on Home' }).click();
		await expect(page.getByText('Shown on Home')).toBeVisible();
	}

	await page.goto('/');
	const titles = () =>
		page
			.locator('main [data-slot="collapsible"] h2')
			.filter({ hasText: /shelf/ })
			.allTextContents()
			.then((all) => all.map((title) => title.trim()));
	await expect.poll(titles).toEqual([first.name, second.name]);
	// The first cannot go up, and with only one that could move each way the buttons say so.
	await expect(
		homeSection(page, first.name).getByRole('button', { name: `Move ${first.name} up` })
	).toHaveAttribute('aria-disabled', 'true');

	const down = homeSection(page, first.name).getByRole('button', {
		name: `Move ${first.name} down`
	});
	await down.click();
	await expect.poll(titles).toEqual([second.name, first.name]);
	await expect(down).toBeFocused();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await homeSection(page, second.name).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/home-reorder-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await homeSection(page, second.name).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/home-reorder-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.reload();
	await expect.poll(titles).toEqual([second.name, first.name]);
	await homeSection(page, first.name)
		.getByRole('button', { name: `Move ${first.name} up` })
		.click();
	await expect.poll(titles).toEqual([first.name, second.name]);
});
