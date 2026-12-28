import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** The connect box on an item's page (#1041, #1052). */
const { makeItem, makeItemType, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

test('two items with the same name are picked one after the other and connected together', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Sig').replace(/\W+/g, '');
	const signature = await makeItemType(request, `${stamp} Signature`);
	const poster = await makeItem(request, `${stamp} Poster`);
	const name = `${stamp} Val Kilmer`;
	await makeItem(request, name, signature.slug);
	await makeItem(request, name, signature.slug);
	const res = await request.post('/api/v1/edge-types', {
		data: { slug: `${stamp.toLowerCase()}-signed`, label: `${stamp} Signed` }
	});
	expect(res.status(), await res.text()).toBe(201);
	const signed = (await res.json()) as { id: string; slug: string; label: string };
	edgeTypeIds.push(signed.id);

	await page.goto(`/items/${poster.id}`);
	const connection = page.getByLabel('Connection', { exact: true });
	await connection.fill(signed.label);
	await page.getByRole('button', { name: signed.label, exact: true }).click();
	// The chosen relationship shows by its name, not its slug.
	await expect(connection).toHaveValue(signed.label);

	const search = page.getByPlaceholder('Search items…');
	await search.fill(name);
	const offered = page.getByRole('button', { name: new RegExp(`^${name}`) });
	await expect(offered).toHaveCount(2);
	// The list shows whole on desktop, not cut off by the card it opens from.
	const list = offered.last();
	await expect(list).toBeInViewport();
	const card = page.getByText('Connected to').locator('xpath=ancestor::*[@data-slot="card"][1]');
	expect(await card.evaluate((el) => getComputedStyle(el).overflow)).toBe('visible');
	// Each result names its type, so the two can be told from other items.
	await expect(offered.first().getByTestId('item-type-badge')).toContainText(signature.label);
	await offered.first().click();
	// The list stays open with the one left, so it is picked straight after.
	await expect(offered).toHaveCount(1);
	await offered.first().click();
	await expect(page.getByRole('button', { name: `Remove ${name}` })).toHaveCount(2);
	await expect(connection).toHaveValue(signed.label);

	await page.getByRole('button', { name: 'Connect items' }).click();
	await expect(page.getByText('2 items connected')).toBeVisible();
	const edges = await (await request.get(`/api/v1/edges?node_id=${poster.id}`)).json();
	expect(edges.filter((e: { type: string }) => e.type === signed.slug)).toHaveLength(2);

	// Both show as cards under the relationship, each naming its type (#1042).
	const group = page.getByRole('region', { name: new RegExp(`^${signed.label}`) });
	await expect(group.getByTestId('connection-card')).toHaveCount(2);
	await expect(group.getByTestId('item-type-badge').first()).toContainText(signature.label);
	// Each card fills its column, however long the name on it.
	const spare = await group
		.getByTestId('connection-card')
		.evaluateAll((cards) => cards.map((c) => c.parentElement!.clientWidth - c.clientWidth));
	for (const gap of spare) expect(Math.abs(gap)).toBeLessThanOrEqual(2);
	// Add starts the connect box with that relationship chosen.
	await connection.fill('');
	await group.getByRole('button', { name: /^Add/ }).click();
	await expect(connection).toHaveValue(signed.label);
	await expect(search).toBeFocused();
});

test('an item that does not exist yet is created from the connect box and connected', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Make').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const signature = await makeItem(request, `${stamp} Val Kilmer`);
	const res = await request.post('/api/v1/edge-types', {
		data: {
			slug: `${stamp.toLowerCase()}-by`,
			label: `${stamp} Signed by`,
			target_types: [person.slug]
		}
	});
	expect(res.status(), await res.text()).toBe(201);
	const by = (await res.json()) as { id: string; slug: string; label: string };
	edgeTypeIds.push(by.id);

	await page.goto(`/items/${signature.id}`);
	await page.getByLabel('Connection', { exact: true }).fill(by.label);
	await page.getByRole('button', { name: by.label, exact: true }).click();
	// With nothing typed, this item's own name is offered, as the one type the end allows.
	await page.getByPlaceholder('Search items…').focus();
	const create = page.getByRole('button', {
		name: `Create “${signature.name}” as ${person.label}`
	});
	await create.click();
	await expect(page).toHaveURL(new RegExp(signature.id));
	await expect(page.getByRole('button', { name: `Remove ${signature.name}` })).toBeVisible();

	await page.getByPlaceholder('Search items…').blur();
	await page.getByRole('button', { name: 'Connect item', exact: true }).click();
	const group = page.getByRole('region', { name: new RegExp(`^${by.label}`) });
	await expect(group.getByTestId('item-type-badge')).toContainText(person.label);

	const edges = (await (await request.get(`/api/v1/edges?node_id=${signature.id}`)).json()) as {
		type: string;
		target_id: string;
	}[];
	const made = edges.find((e) => e.type === by.slug)!.target_id;
	const item = await (await request.get(`/api/v1/nodes/${made}`)).json();
	expect(item).toMatchObject({ name: signature.name, type: person.slug });
	await request.delete(`/api/v1/nodes/${made}`);
});

test('a relationship can be connected from its other end (#1078)', async ({ page, request }) => {
	const stamp = uniqueName('Rev').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const signature = await makeItemType(request, `${stamp} Signature`);
	const name = `${stamp} James Tolkan`;
	const autograph = await makeItem(request, name, signature.slug);
	const res = await request.post('/api/v1/edge-types', {
		data: {
			slug: `${stamp.toLowerCase()}-signed`,
			label: `${stamp} Signed`,
			reverse_label: `${stamp} Autographed by`,
			directional: true,
			source_types: [person.slug],
			target_types: [signature.slug]
		}
	});
	expect(res.status(), await res.text()).toBe(201);
	const signed = (await res.json()) as { id: string; slug: string };
	edgeTypeIds.push(signed.id);

	await page.goto(`/items/${autograph.id}`);
	const connection = page.getByLabel('Connection', { exact: true });
	await connection.fill(stamp);
	// Only the reading a signature can start is offered.
	await expect(page.getByRole('button', { name: `${stamp} Signed`, exact: true })).toHaveCount(0);
	await page.getByRole('button', { name: `${stamp} Autographed by` }).click();
	await expect(connection).toHaveValue(`${stamp} Autographed by`);
	await page.getByPlaceholder('Search items…').focus();
	await page.getByRole('button', { name: `Create “${name}” as ${person.label}` }).click();
	await page.getByPlaceholder('Search items…').blur();
	await page.getByRole('button', { name: 'Connect item', exact: true }).click();

	const group = page.getByRole('region', { name: new RegExp(`^${stamp} Autographed by`) });
	await expect(group.getByTestId('item-type-badge')).toContainText(person.label);
	const edges = (await (await request.get(`/api/v1/edges?node_id=${autograph.id}`)).json()) as {
		type: string;
		source_id: string;
		target_id: string;
	}[];
	const edge = edges.find((e) => e.type === signed.slug)!;
	// The person signed the signature, not the other way round.
	expect(edge.target_id).toBe(autograph.id);

	// Add on the incoming group starts the same reading again.
	await connection.fill('');
	await group.getByRole('button', { name: /^Add/ }).click();
	await expect(connection).toHaveValue(`${stamp} Autographed by`);
	await request.delete(`/api/v1/nodes/${edge.source_id}`);
});

async function limitedConnection(
	request: APIRequestContext,
	stamp: string,
	label: string,
	target: string
) {
	const res = await request.post('/api/v1/edge-types', {
		data: { slug: `${stamp.toLowerCase()}-by`, label: `${stamp} ${label}`, target_types: [target] }
	});
	expect(res.status(), await res.text()).toBe(201);
	const made = (await res.json()) as { id: string; slug: string; label: string };
	edgeTypeIds.push(made.id);
	return made;
}

async function chooseConnection(page: Page, itemId: string, label: string) {
	await page.goto(`/items/${itemId}`);
	await page.getByLabel('Connection', { exact: true }).fill(label);
	await page.getByRole('button', { name: label, exact: true }).click();
}

test('an item already holding the name is offered before creating another (#1149)', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Have').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const name = `Val Kilmer ${stamp.slice(-6)}`;
	const signature = await makeItem(request, name);
	const existing = await makeItem(request, name, person.slug);
	const by = await limitedConnection(request, stamp, 'Signed by', person.slug);

	await chooseConnection(page, signature.id, by.label);
	await page.getByPlaceholder('Search items…').focus();
	await expect(page.getByText(`You already have “${name}”`)).toBeVisible();
	await expect(
		page.getByRole('button', { name: `Create “${name}” as ${person.label}` })
	).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/namesake-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${shots}/namesake-phone.png` });
	}
	const rows = page.getByRole('button', { name: new RegExp(`^${name}`) });
	await expect(rows).toHaveCount(1);
	await rows.click();
	await page.getByPlaceholder('Search items…').blur();
	await page.getByRole('button', { name: 'Connect item', exact: true }).click();

	await expect(page.getByText('1 item connected')).toBeVisible();
	const edges = (await (await request.get(`/api/v1/edges?node_id=${signature.id}`)).json()) as {
		target_id: string;
	}[];
	expect(edges.map((e) => e.target_id)).toEqual([existing.id]);
});

test('a newly created item is found at its sources, linked and filled in (#1149)', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Find').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const name = `Val Kilmer ${stamp.slice(-6)}`;
	const signature = await makeItem(request, name);
	const by = await limitedConnection(request, stamp, 'Signed by', person.slug);

	// The server is answered by the page, so no source is needed.
	const source = (provider: string, label: string) => ({
		provider,
		provider_label: label,
		kind: 'person',
		kind_label: 'People',
		link: null,
		attribution: `Data from ${label}`,
		website: null,
		gave: [],
		search_hint: null
	});
	const record = (id: string, title: string) => ({
		external_id: id,
		title,
		details: ['Actor'],
		image_url: null,
		url: null
	});
	const searched: unknown[] = [];
	const linked: string[] = [];
	// Answers held back until released, so the progress while waiting can be seen.
	let answerSearch!: () => void;
	const searchHeld = new Promise<void>((done) => (answerSearch = done));
	let answerLink!: () => void;
	const linkHeld = new Promise<void>((done) => (answerLink = done));
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({ json: [source('wikidata', 'Wikidata'), source('tmdb', 'TMDB')] })
	);
	await page.route('**/enrichment/items/*/search', async (route) => {
		const body = route.request().postDataJSON() as { provider: string };
		searched.push(body);
		await searchHeld;
		return route.fulfill({
			json: {
				records: [
					{ record: record(`${body.provider}-1`, `${name} at ${body.provider}`), other_items: 0 }
				],
				has_more: false
			}
		});
	});
	await page.route('**/enrichment/items/*/links/*', async (route) => {
		const provider = route.request().url().split('/').pop()!;
		linked.push(provider);
		await linkHeld;
		return route.fulfill({
			json: {
				external_id: `${provider}-1`,
				kind: 'person',
				fetched_at: '2026-12-05T12:00:00Z',
				applied_at: null
			}
		});
	});
	await page.route('**/enrichment/items/*/suggestions', (route) =>
		route.fulfill({
			json: [
				{
					provider: 'tmdb',
					provider_label: 'TMDB',
					kind: 'person',
					kind_label: 'People',
					type_ids: [],
					records: [{ ...record('tmdb-9', 'The very same person'), item_ids: [] }],
					has_more: false
				}
			]
		})
	);
	await page.route('**/enrichment/items/*/review', (route) =>
		route.fulfill({
			json: {
				version: '2026-12-05T12:00:00Z',
				provider: 'wikidata',
				external_id: 'wikidata-1',
				kind: 'person',
				linked: true,
				can_apply: true,
				fields: { name: 'Name' },
				own_fields: [],
				taken_keys: ['name'],
				choice_offers: [],
				rows: [],
				unmapped: [],
				attribution: 'Data from Wikidata'
			}
		})
	);

	await chooseConnection(page, signature.id, by.label);
	await page.getByPlaceholder('Search items…').focus();
	await page.getByRole('button', { name: `Create “${name}” as ${person.label}` }).click();

	const dialog = page.getByRole('dialog', { name: `Find “${name}” at your sources` });
	// While the sources are asked, each says it is looking and the search shows it is working.
	await expect(dialog.getByText('Looking…')).toHaveCount(2);
	// Still pressable: a new search replaces one that is waiting.
	await expect(dialog.getByRole('button', { name: 'Searching…' })).toBeEnabled();
	if (process.env.SHOTS_DIR)
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/looking.png` });
	answerSearch();
	await expect(dialog.getByText(`${name} at wikidata`)).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Search', exact: true })).toBeEnabled();
	await expect(dialog.getByText(`${name} at tmdb`)).toBeVisible();
	// Searching is all that has happened: nothing links or fills in by itself.
	expect(searched).toEqual([
		expect.objectContaining({ text: name }),
		expect.objectContaining({ text: name })
	]);
	expect(linked).toEqual([]);
	await expect(dialog.getByRole('button', { name: 'Fill in', exact: true })).toHaveCount(0);

	const linkWikidata = dialog.getByRole('button', { name: `Link ${name} at wikidata` });
	await linkWikidata.click();
	// The pressed Link says it is linking; the others wait.
	await expect(linkWikidata).toHaveText('Linking…');
	await expect(linkWikidata).toHaveAttribute('aria-busy', 'true');
	if (process.env.SHOTS_DIR)
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/linking.png` });
	await expect(dialog.getByRole('button', { name: `Link ${name} at tmdb` })).toBeDisabled();
	answerLink();
	await expect(dialog.getByText(`Linked to ${name} at wikidata`).first()).toBeVisible();
	await expect(dialog.getByText('The very same person')).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/find-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await page.screenshot({ path: `${shots}/find-phone.png` });
	}
	await dialog.getByRole('button', { name: 'Fill in', exact: true }).click();
	await expect(dialog).toBeHidden();
	const review = page.getByRole('dialog');
	await expect(review).toContainText('Data from Wikidata');
	await review
		.getByRole('button', { name: /^(Cancel|Close)$/ })
		.first()
		.click();

	// Back at the connect box, with the new item picked and still to be connected.
	await expect(page.getByRole('button', { name: `Remove ${name}` })).toBeVisible();
	await page.getByRole('button', { name: 'Connect item', exact: true }).click();
	await expect(page.getByText('1 item connected')).toBeVisible();
	const edges = (await (await request.get(`/api/v1/edges?node_id=${signature.id}`)).json()) as {
		target_id: string;
	}[];
	await request.delete(`/api/v1/nodes/${edges[0].target_id}`);
});

test('finding a new item at its sources offers Not a match, Link and enrich, and says what else is linked', async ({
	page,
	request
}) => {
	const stamp = uniqueName('Judge').replace(/\W+/g, '');
	const person = await makeItemType(request, `${stamp} Person`);
	const name = `Val Kilmer ${stamp.slice(-6)}`;
	const signature = await makeItem(request, name);
	const by = await limitedConnection(request, stamp, 'Signed by', person.slug);
	const record = (id: string, title: string) => ({
		external_id: id,
		title,
		details: ['Actor'],
		image_url: null,
		url: null
	});
	const ruledOut: unknown[] = [];
	const source = (provider: string, label: string, linked: boolean) => ({
		provider,
		provider_label: label,
		kind: 'person',
		kind_label: 'People',
		link: linked
			? {
					external_id: `${provider}-1`,
					kind: 'person',
					fetched_at: '2026-12-05T12:00:00Z',
					applied_at: null
				}
			: null,
		attribution: null,
		website: null,
		gave: [],
		search_hint: null
	});
	// Once enriched, Wikidata is linked by a shared id as well.
	let enrichedYet = false;
	await page.route('**/enrichment/items/*/sources', (route) =>
		route.fulfill({
			json: [source('tmdb', 'TMDB', enrichedYet), source('wikidata', 'Wikidata', enrichedYet)]
		})
	);
	await page.route('**/enrichment/items/*/search', (route) =>
		route.fulfill({
			json: {
				records: [
					{ record: record('tmdb-1', name), other_items: 2 },
					{ record: record('tmdb-2', `${name} Jr`), other_items: 0 }
				],
				has_more: false
			}
		})
	);
	await page.route('**/enrichment/items/*/rejections', (route) => {
		ruledOut.push(route.request().postDataJSON());
		return route.fulfill({
			status: 201,
			json: {
				id: '0195c0de-0000-7000-8000-000000000003',
				provider: 'tmdb',
				kind: 'person',
				external_id: 'tmdb-2',
				title: `${name} Jr`,
				detail: 'Actor',
				created_at: '2026-12-27T12:00:00Z'
			}
		});
	});
	await page.route('**/enrichment/items/*/suggestions', (route) => route.fulfill({ json: [] }));

	// The connection spec runs on a desktop window; a phone's is taken by asking for one.
	if (process.env.SHOTS_PHONE) await page.setViewportSize({ width: 360, height: 740 });
	await chooseConnection(page, signature.id, by.label);
	await page.getByPlaceholder('Search items…').focus();
	await page.getByRole('button', { name: `Create “${name}” as ${person.label}` }).click();

	const dialog = page.getByRole('dialog', { name: `Find “${name}” at your sources` });
	const tmdb = dialog.getByRole('region', { name: 'TMDB' });
	// As on the item page: how many of your other items a record is on.
	await expect(tmdb.getByText('Also matched to 2 other items')).toBeVisible();
	await tmdb.getByRole('button', { name: `${name} Jr at TMDB is not a match` }).click();
	await expect(tmdb.getByText(`${name} Jr`, { exact: true })).toHaveCount(0);
	await expect(tmdb.getByText(name, { exact: true })).toBeVisible();
	expect(ruledOut).toEqual([expect.objectContaining({ provider: 'tmdb', external_id: 'tmdb-2' })]);
	const shots = process.env.SHOTS_DIR;
	if (shots)
		await page.screenshot({
			path: `${shots}/find-judge-${process.env.SHOTS_PHONE ? 'phone' : 'desktop'}.png`
		});

	// Link and enrich links the record, then fills the new item in at once, with Undo.
	const asked: string[] = [];
	await page.route('**/enrichment/items/*/links/*', (route) => {
		asked.push('link');
		return route.fulfill({
			json: {
				external_id: 'tmdb-1',
				kind: 'person',
				fetched_at: '2026-12-05T12:00:00Z',
				applied_at: null
			}
		});
	});
	await page.route('**/enrichment/items/*/enrich', (route) => {
		asked.push('enrich');
		enrichedYet = true;
		return route.fulfill({
			json: {
				outcome: 'filled',
				linked: ['wikidata'],
				applied: ['born'],
				skipped: [],
				filled_by: { tmdb: 1 },
				review: {},
				group_id: '00000000-0000-7000-8000-0000000000a2'
			}
		});
	});
	await tmdb.getByRole('button', { name: `Link and enrich ${name} at TMDB` }).click();
	await expect(tmdb.getByText(`Linked to ${name}`)).toBeVisible();
	// What Enrich linked by a shared id is shown linked, with nothing left to pick there.
	const wikidata = dialog.getByRole('region', { name: 'Wikidata' });
	await expect(wikidata.getByText('Linked by a shared id')).toBeVisible();
	await expect(wikidata.getByRole('button', { name: /^Link / })).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Undo' })).toBeVisible();
	expect(asked).toEqual(['link', 'enrich']);
});
