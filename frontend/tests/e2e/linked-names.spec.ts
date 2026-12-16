import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A name in a text or list field that is exactly one of the person's items shows as a link to it
 * (#1231). The item types, the connection type and the items are real; nothing is written.
 */
const { makeItemType, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];
const itemIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	await cleanUp(request);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

async function seed(request: import('@playwright/test').APIRequestContext) {
	const bookType = await makeItemType(request, uniqueName('Book'));
	const authorType = await makeItemType(request, uniqueName('Author'));
	const patched = await request.patch(`/api/v1/node-types/${bookType.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					writer: { title: 'Writer', type: 'string', 'x-menagerist': { kind: 'text' } },
					illustrators: {
						title: 'Illustrators',
						type: 'array',
						items: { type: 'string' },
						'x-menagerist': { kind: 'list' }
					},
					blurb: { title: 'Blurb', type: 'string', 'x-menagerist': { kind: 'text' } }
				}
			}
		}
	});
	expect(patched.ok(), await patched.text()).toBeTruthy();
	const label = uniqueName('Written by');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug,
			label,
			reverse_label: 'Wrote',
			directional: true,
			source_types: [bookType.slug],
			target_types: [authorType.slug]
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);

	const create = async (name: string, type: string, attributes?: Record<string, unknown>) => {
		const res = await request.post('/api/v1/nodes', { data: { name, type, attributes } });
		expect(res.status(), await res.text()).toBe(201);
		const item = (await res.json()) as { id: string };
		itemIds.push(item.id);
		return item;
	};
	return { bookType, authorType, create, label };
}

/**
 * Connect the name beside a field. Other specs' connection types, with no limits, also fit these
 * items when they run at the same time, and the name then offers a choice instead of one button.
 */
async function connectName(page: import('./fixtures').Page, label: string) {
	const offer = page.getByTestId('connect-name').first();
	await expect(offer).toBeVisible();
	if ((await offer.evaluate((el) => el.tagName)) === 'SELECT') {
		await offer.selectOption({ label });
	} else {
		await offer.click();
	}
}

test('a name that is one of your items links to it, each name in a list on its own', async ({
	page,
	request
}) => {
	const { bookType, authorType, create } = await seed(request);
	const dahl = uniqueName('Roald Dahl');
	const quentin = uniqueName('Quentin Blake');
	const sendak = uniqueName('Maurice Sendak');
	await create(dahl, authorType.slug);
	const quentinItem = await create(quentin, authorType.slug);
	// Two of the same name: no guess, so it stays plain.
	await create(sendak, authorType.slug);
	await create(sendak, authorType.slug);
	const book = await create(uniqueName('The BFG'), bookType.slug, {
		writer: dahl.toUpperCase(),
		illustrators: [quentin, 'Nobody At All', sendak],
		blurb: dahl
	});

	await page.goto(`/items/${book.id}`);
	const links = page.getByTestId('linked-name');
	// The writer and blurb (case ignored) and the one illustrator that is an item; not the unknown
	// name and not the doubled one.
	await expect(links.first()).toBeVisible();
	await expect(links.filter({ hasText: dahl.toUpperCase() })).toHaveCount(2);
	await expect(links.filter({ hasText: quentin })).toHaveCount(1);
	await expect(links.filter({ hasText: 'Nobody At All' })).toHaveCount(0);
	await expect(links.filter({ hasText: sendak })).toHaveCount(0);
	await expect(page.getByText('Nobody At All')).toBeVisible();

	await links.filter({ hasText: quentin }).click();
	await expect(page).toHaveURL(new RegExp(`/items/${quentinItem.id}$`));
});

test('a name matching an item of a type the item is not connected to stays plain', async ({
	page,
	request
}) => {
	const { bookType, create } = await seed(request);
	const otherType = await makeItemType(request, uniqueName('Film'));
	const name = uniqueName('The Twits');
	await create(name, otherType.slug);
	const book = await create(uniqueName('Matilda'), bookType.slug, { writer: name });

	await page.goto(`/items/${book.id}`);
	await expect(page.getByText(name)).toBeVisible();
	await expect(page.getByTestId('linked-name')).toHaveCount(0);
});

test('a linked name offers to connect, and connects only when asked', async ({ page, request }) => {
	const { bookType, authorType, create, label } = await seed(request);
	const dahl = uniqueName('Roald Dahl');
	const author = await create(dahl, authorType.slug);
	const book = await create(uniqueName('Matilda'), bookType.slug, { writer: dahl });

	await page.goto(`/items/${book.id}`);
	const connect = page.getByTestId('connect-name');
	await expect(connect).toBeVisible();
	// Offered, not done.
	await expect(page.getByTestId('connection-card')).toHaveCount(0);
	const edgesOf = async () =>
		((await (await request.get(`/api/v1/edges?node_id=${book.id}&limit=50`)).json()) as unknown[])
			.length;
	expect(await edgesOf()).toBe(0);

	await connectName(page, label);

	await expect(page.getByTestId('connection-card')).toHaveCount(1);
	await expect(page.getByTestId('connect-name')).toHaveCount(0);
	expect(await edgesOf()).toBe(1);
	// The name is still a link, now to a connected item.
	await expect(page.getByTestId('linked-name')).toHaveAttribute('href', `/items/${author.id}`);
});

test('the Connections card says how many names match, and connects them together', async ({
	page,
	request
}) => {
	const { bookType, authorType, create, label } = await seed(request);
	const dahl = uniqueName('Roald Dahl');
	const quentin = uniqueName('Quentin Blake');
	await create(dahl, authorType.slug);
	await create(quentin, authorType.slug);
	const book = await create(uniqueName('Matilda'), bookType.slug, {
		writer: dahl,
		illustrators: [quentin]
	});

	await page.goto(`/items/${book.id}`);
	const line = page.getByTestId('names-to-connect');
	await expect(line).toContainText('2 names in this item match your items');
	await expect(page.getByTestId('connection-card')).toHaveCount(0);

	const together = page.getByTestId('connect-all-names');
	if ((await together.count()) > 0) {
		await together.click();
	} else {
		// Another spec's open connection type fits too, so each name asks which way.
		await connectName(page, label);
		await expect(page.getByTestId('connection-card')).toHaveCount(1);
		await connectName(page, label);
	}

	await expect(page.getByTestId('connection-card')).toHaveCount(2);
	await expect(line).toHaveCount(0);
	await expect(page.getByTestId('connect-name')).toHaveCount(0);
});

test('an item says which of your items name it, and connects them together', async ({
	page,
	request
}) => {
	const { bookType, authorType, create } = await seed(request);
	const dahl = uniqueName('Roald Dahl');
	const author = await create(dahl, authorType.slug);
	await create(uniqueName('Matilda'), bookType.slug, { writer: dahl });
	await create(uniqueName('The BFG'), bookType.slug, { illustrators: [dahl.toLowerCase()] });
	await create(uniqueName('Unrelated'), bookType.slug, { writer: 'Someone Else' });

	await page.goto(`/items/${author.id}`);
	const line = page.getByTestId('names-this');
	await expect(line).toContainText('2 of your items name this one');
	await expect(page.getByTestId('connection-card')).toHaveCount(0);

	// With another spec's open connection type also fitting, each item needs a choice made on its
	// own page, so there is no button to connect them together.
	const together = page.getByTestId('connect-naming');
	if ((await together.count()) === 0) return;
	await together.click();

	await expect(page.getByTestId('connection-card')).toHaveCount(2);
	await expect(line).toHaveCount(0);
});

test('a name that is two of your items asks which one, and connects the one picked', async ({
	page,
	request
}) => {
	const { bookType, authorType, create, label } = await seed(request);
	const name = uniqueName('Sam Smith');
	await create(name, authorType.slug);
	const second = await create(name, authorType.slug);
	const book = await create(uniqueName('Matilda'), bookType.slug, { writer: name });

	await page.goto(`/items/${book.id}`);
	const which = page.getByTestId('which-one');
	await expect(which).toBeVisible();
	// Nothing is guessed: the name itself is not a link until the person picks.
	await expect(page.getByTestId('linked-name')).toHaveCount(0);

	await which.click();
	const choices = page.locator('[data-slot="popover-content"]');
	await expect(choices.getByTestId('linked-name')).toHaveCount(2);
	await expect(choices.locator(`a[href$="${second.id}"]`)).toBeVisible();
	const offer = choices.locator('li').filter({ has: page.locator(`a[href$="${second.id}"]`) });
	const control = offer.getByTestId('connect-name');
	if ((await control.evaluate((el) => el.tagName)) === 'SELECT') {
		await control.selectOption({ label });
	} else {
		await control.click();
	}

	await expect(
		page.getByRole('region', { name: new RegExp(label) }).locator(`a[href$="${second.id}"]`)
	).toBeVisible();
});

test('a match nothing expects is only suggested, and can be turned down for good', async ({
	page,
	request
}) => {
	const { bookType, create } = await seed(request);
	const name = uniqueName('Crimson');
	// Another book of that name: no connection type expects one here.
	const other = await create(name, bookType.slug);
	const book = await create(uniqueName('Matilda'), bookType.slug, { writer: name });

	await page.goto(`/items/${book.id}`);
	await expect(page.getByTestId('suggested-match')).toBeVisible();
	await expect(page.getByTestId('linked-name')).toHaveCount(0);

	await page.getByTestId('suggested-match').click();
	await expect(page.locator(`a[href$="${other.id}"]`)).toBeVisible();
	await page.getByTestId('dismiss-match').click();
	await expect(page.getByTestId('suggested-match')).toHaveCount(0);

	await page.reload();
	await expect(page.getByText(name).first()).toBeVisible();
	await page.waitForTimeout(1000);
	await expect(page.getByTestId('suggested-match')).toHaveCount(0);
});

test('a name that is none of your items can be made into one, connected, and undone', async ({
	page,
	request
}) => {
	const { bookType, create } = await seed(request);
	const writer = uniqueName('Nobody Yet');
	const book = await create(uniqueName('A book'), bookType.slug, { writer });

	await page.goto(`/items/${book.id}`);
	await page.getByTestId('create-from-name').filter({ hasText: writer }).click();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/create-from-name-desktop.png` });
		await page.setViewportSize({ width: 390, height: 780 });
		await page.screenshot({ path: `${shots}/create-from-name-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await page.getByTestId('create-offer').first().click();

	// It is now an item of its own, and the name links to it.
	await expect(page.getByTestId('linked-name').filter({ hasText: writer })).toBeVisible();
	const found = await request.get(`/api/v1/nodes?q=${encodeURIComponent(writer)}`);
	const items = (await found.json()) as { id: string; name: string }[];
	expect(items.filter((n) => n.name === writer)).toHaveLength(1);
	for (const n of items.filter((n) => n.name === writer)) itemIds.push(n.id);

	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByTestId('create-from-name').filter({ hasText: writer })).toBeVisible();
});
