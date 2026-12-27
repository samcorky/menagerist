import type { APIRequestContext, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeItem, makeCollection, addToCollection, cleanUp } = ownedData();
let made: string[] = [];
test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const address of made) await request.delete(address);
	made = [];
});

const SHOTS = process.env.SHOTS_DIR;
const DATE = { type: 'string', 'x-menagerist': { kind: 'partialdate' } };

/** The page on desktop and on a phone, for a pull request. */
async function shoot(page: Page, name: string, at?: string) {
	if (!SHOTS) return;
	const scroll = async () => {
		if (at) await page.getByTestId(at).scrollIntoViewIfNeeded();
	};
	await scroll();
	await page.waitForTimeout(500);
	await page.screenshot({ path: `${SHOTS}/${name}-desktop.png` });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(500);
	await scroll();
	await page.screenshot({ path: `${SHOTS}/${name}-phone.png` });
	await page.setViewportSize({ width: 1280, height: 720 });
}

/** A poster printed in 1979 and signed by two people, each on a date of its own. */
async function signedPoster(request: APIRequestContext, word: string) {
	const slug = uniqueName('poster').toLowerCase().replaceAll(' ', '-');
	const create = async (route: string, data: object) => {
		const response = await request.post(`/api/v1/${route}`, { data });
		expect(response.status(), await response.text()).toBe(201);
		const { id } = (await response.json()) as { id: string };
		return id;
	};
	const type = await create('node-types', {
		slug,
		label: 'Poster',
		icon: 'image',
		colour: 'blue',
		attributes_schema: {
			type: 'object',
			properties: { printed: { ...DATE, title: 'Printed' } }
		}
	});
	const signature = await create('edge-types', {
		slug: `signed-${slug}`,
		label: 'Signed by',
		reverse_label: 'Signed',
		attributes_schema: {
			type: 'object',
			properties: { signed_on: { ...DATE, title: 'Signed on' } }
		}
	});
	made.push(`/api/v1/node-types/${type}`, `/api/v1/edge-types/${signature}`);
	const poster = await makeItem(request, `Alien poster ${word}`, slug);
	const printed = await request.patch(`/api/v1/nodes/${poster.id}`, {
		data: { attributes: { printed: '1979' } }
	});
	expect(printed.ok(), await printed.text()).toBeTruthy();
	const people: Record<string, string> = {};
	for (const [name, when] of [
		['Sigourney Weaver', '2023-05-01'],
		['Ridley Scott', '2019-10-12']
	]) {
		people[name] = (await makeItem(request, `${name} ${word}`)).id;
		await create('edges', {
			source_id: poster.id,
			target_id: people[name],
			type: `signed-${slug}`,
			attributes: { signed_on: when }
		});
	}
	return { poster: poster.id, people, slug };
}

test('timeline: a poster is seen gaining its signatures', async ({ page, request }) => {
	const word = `ink${Date.now()}`;
	const { poster, people } = await signedPoster(request, word);

	await page.goto(`/items/${poster}`);
	const card = page.getByTestId('item-timeline');
	const events = card.getByRole('listitem');
	await expect(events).toHaveText([
		/^\s*Printed\s*$/,
		new RegExp(`Signed by\\s+Ridley Scott ${word}\\s+(12 October|October 12,) 2019\\s+· Signed on`),
		new RegExp(`Signed by\\s+Sigourney Weaver ${word}\\s+(1 May|May 1,) 2023\\s+· Signed on`)
	]);
	await expect(card.getByRole('heading', { level: 3 })).toHaveText(['1979', '2019', '2023']);
	await shoot(page, 'item', 'item-timeline');
	await card.getByRole('button', { name: 'Oldest first' }).click();
	await expect(events.first()).toContainText('Sigourney Weaver');

	// One removed leaves it, however long the server takes to remove it.
	await page.route('**/api/v1/edges/*', async (route) => {
		await new Promise((done) => setTimeout(done, 1000));
		await route.continue();
	});
	await page
		.getByRole('button', { name: new RegExp(`(Remove|Delete).*Sigourney Weaver ${word}`) })
		.click();
	await expect(events).toHaveCount(2);
	await expect(card).not.toContainText('Sigourney Weaver');

	// From the person's side it is what they signed.
	await page.goto(`/items/${people['Ridley Scott']}`);
	await expect(events).toHaveText([/Signed\s+Alien poster/]);
});

test('timeline: a view of the items and of a collection, that goes to a period', async ({
	page,
	request
}) => {
	const word = `ink${Date.now()}`;
	const { poster, people } = await signedPoster(request, word);
	const shelf = await makeCollection(request, `Shelf ${word}`);
	await addToCollection(request, shelf.id, [poster]);
	const plain = await makeItem(request, `Undated ${word}`);

	await page.goto(`/items?q=${word}`);
	await page.getByRole('button', { name: 'Timeline view' }).click();
	const line = page.getByRole('status').filter({ hasText: /^\s*\d+ dates?( in .+)?\s*$/ });
	await expect(line).toHaveText('3 dates');
	const events = page.locator('ol').getByRole('listitem');
	await expect(events.first()).toContainText('Sigourney Weaver');
	await shoot(page, 'items');

	// Decade, year, month, and back; nothing is lost on the way to an item and back.
	const chart = page.getByRole('list', { name: 'Dates by period' });
	await chart.getByRole('button', { name: '2010s: 1 date' }).click();
	await expect(line).toHaveText('1 date in the 2010s');
	await chart.getByRole('button', { name: '2019: 1 date' }).click();
	await chart.getByRole('button', { name: 'October 2019: 1 date' }).click();
	await expect(line).toHaveText('1 date in October 2019');
	await events.getByRole('link', { name: `Ridley Scott ${word}` }).click();
	await expect(page).toHaveURL(new RegExp(`/items/${people['Ridley Scott']}`));
	// Going back while the item page is still loading is ignored, so wait for it.
	await expect(page.getByTestId('item-timeline')).toBeVisible();
	await page.goBack();
	await expect(line).toHaveText('1 date in October 2019');
	await page.getByRole('navigation', { name: 'Period' }).getByText('All dates').click();
	await expect(line).toHaveText('3 dates');

	// One kind of date, the other way round, and what has none.
	await page.getByRole('combobox', { name: 'Which dates' }).selectOption('Printed');
	await expect(line).toHaveText('1 date');
	await page.getByRole('combobox', { name: 'Which dates' }).selectOption('Every date');
	// Dates that would not load are not shown as those of another period.
	await page.route('**/nodes/timeline', (route) => route.abort());
	await chart.getByRole('button', { name: '2010s: 1 date' }).click();
	await expect(page.getByText("Couldn't read these dates.")).toBeVisible();
	await expect(events).toHaveCount(0);
	await page.unroute('**/nodes/timeline');
	await page.getByRole('button', { name: 'Try again' }).click();
	await expect(events).toHaveCount(1);
	await page.getByRole('navigation', { name: 'Period' }).getByText('All dates').click();
	await page.getByRole('button', { name: 'Newest first' }).click();
	await expect(events.first()).toContainText('Printed');
	await page.getByRole('button', { name: '1 item has no date' }).click();
	const dialog = page.getByRole('dialog', { name: 'No date' });
	await dialog.getByRole('link', { name: `Undated ${word}` }).click();
	await expect(page).toHaveURL(new RegExp(`/items/${plain.id}`));

	await page.goto(`/collections/${shelf.id}`);
	await page.getByRole('button', { name: 'Timeline view' }).click();
	await expect(line).toHaveText('3 dates');
});

test('timeline: a page of Explore, kept by name', async ({ page, request }) => {
	const word = `ink${Date.now()}`;
	const { slug } = await signedPoster(request, word);
	await page.goto('/explore');
	await page
		.getByRole('main')
		.getByRole('link', { name: /^Timeline/ })
		.click();
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Timeline');
	const search = page.getByPlaceholder('Search your items…');
	await search.fill(word);
	await expect(page).toHaveURL(new RegExp(`q=${word}`));
	const line = page.getByRole('status').filter({ hasText: /^\s*\d+ dates?( in .+)?\s*$/ });
	await expect(line).toHaveText('3 dates');
	const chart = page.getByRole('list', { name: 'Dates by period' });
	await chart.getByRole('button', { name: '2010s: 1 date' }).click();
	await expect(line).toHaveText('1 date in the 2010s');
	await expect(page).toHaveURL(/period=2010s/);
	await page.goBack();
	await expect(line).toHaveText('3 dates');
	// Who signed the poster, said under its printing.
	await page.getByRole('button', { name: 'Details' }).click();
	await page.getByRole('menu').getByRole('menuitemcheckbox', { name: 'Signed by' }).click();
	await page.keyboard.press('Escape');
	await expect(page).toHaveURL(new RegExp(`details=to(:|%3A)signed-${slug}`));
	const printed = page.locator('ol').getByRole('listitem').filter({ hasText: 'Printed' });
	// In the order they were connected.
	await expect(printed.getByTestId('event-connections')).toHaveText(
		new RegExp(`^\\s*Signed by Sigourney Weaver ${word}, Ridley Scott ${word}\\s*$`)
	);
	await expect(page.getByRole('button', { name: 'Details (1)' })).toBeVisible();
	await shoot(page, 'explore-details');
	await page.getByRole('combobox', { name: 'Which dates' }).selectOption('Signed on');
	await page.getByRole('button', { name: 'Newest first' }).click();
	await expect(line).toHaveText('2 dates');
	// A connection's date is there whatever type of item is shown.
	const type = page.getByRole('combobox', { name: 'Item type' });
	await type.selectOption(slug);
	await expect(page).toHaveURL(new RegExp(`type=${slug}`));
	await expect(line).toHaveText('2 dates');
	await type.selectOption('');

	await page.getByRole('button', { name: 'Save view' }).click();
	const dialog = page.getByRole('dialog', { name: 'Save view' });
	await dialog.getByRole('textbox', { name: 'Name' }).fill(`Signings ${word}`);
	await dialog.getByRole('button', { name: 'Save view' }).click();
	await expect(page).toHaveURL(new RegExp(`/explore/views/signings-${word}$`));
	made.push(`/api/v1/views/signings-${word}`);

	// Opened afresh it is as it was saved, and a change offers to be kept.
	await page.reload();
	await expect(line).toHaveText('2 dates');
	await expect(search).toHaveValue(word);
	const events = page.locator('ol').getByRole('listitem');
	await expect(events.first()).toContainText('Ridley Scott');
	await shoot(page, 'saved-timeline');
	await expect(page.getByRole('button', { name: 'Details (1)' })).toBeVisible();
	const bar = page.getByRole('region', { name: 'Changed view' });
	await expect(bar).toHaveCount(0);
	await page.getByRole('button', { name: 'Oldest first' }).click();
	await expect(bar).toContainText('Changed since you saved it');
	await bar.getByRole('button', { name: 'Back to saved' }).click();
	await expect(events.first()).toContainText('Ridley Scott');

	await page.goto('/explore');
	await shoot(page, 'explore');
	// One whose date has gone says so, and can show the rest.
	await page.goto(`/explore/timeline?q=${word}&date=item/gone/`);
	await page.getByRole('button', { name: 'Show every date' }).click();
	await expect(line).toHaveText('3 dates');
	await page.goto('/explore');

	const kept = page.locator('[data-slot=item]', { hasText: `Signings ${word}` });
	await expect(kept).toContainText('Timeline');
});

test('timeline: a person can have the dates of what they are connected to', async ({
	page,
	request
}) => {
	const word = `ink${Date.now()}`;
	const { people, slug } = await signedPoster(request, word);
	const ridley = people['Ridley Scott'];
	// A connection with no date of its own, to an item with one.
	const gig = await makeItem(request, `Alien screening ${word}`, slug);
	await request.patch(`/api/v1/nodes/${gig.id}`, { data: { attributes: { printed: '2015-06' } } });
	const joined = await request.post('/api/v1/edges', {
		data: { source_id: ridley, target_id: gig.id, type: 'related-to' }
	});
	expect(joined.status(), await joined.text()).toBe(201);

	await page.goto(`/items/${ridley}`);
	const card = page.getByTestId('item-timeline');
	const events = card.locator('ol').getByRole('listitem');
	await expect(events).toHaveText([/Signed\s+Alien poster/]);
	const choice = card.getByRole('checkbox', { name: 'Dates of connected items' });
	// It stays under the finger while the dates are read, and says when they would not load.
	await page.route('**/nodes/timeline', (route) => route.abort());
	await choice.click();
	await expect(card.getByRole('alert')).toContainText("Couldn't read these dates.");
	await expect(choice).toBeFocused();
	await page.unroute('**/nodes/timeline');
	await card.getByRole('button', { name: 'Try again' }).click();
	// The signature has a date, so when the poster was printed is not one of them.
	await expect(events).toHaveText([/Alien screening .*June 2015/s, /Signed\s+Alien poster/]);
	await shoot(page, 'connected', 'item-timeline');
	await page.reload();
	await expect(choice).toBeChecked();
	await expect(events).toHaveCount(2);
	await choice.click();
	await expect(events).toHaveCount(1);
});

test('timeline: each signature says who made it and where', async ({ page, request }) => {
	const word = `ink${Date.now()}`;
	const slug = (name: string) => `${name}-${word}`;
	const create = async (route: string, data: object) => {
		const response = await request.post(`/api/v1/${route}`, { data });
		expect(response.status(), await response.text()).toBe(201);
		const { id } = (await response.json()) as { id: string };
		return id;
	};
	made.push(
		`/api/v1/node-types/${await create('node-types', {
			slug: slug('signature'),
			label: 'Signature',
			icon: 'pen-tool',
			colour: 'violet',
			attributes_schema: {
				type: 'object',
				properties: {
					signed_on: { ...DATE, title: 'Signed on' },
					position: { type: 'string', title: 'Position', 'x-menagerist': { kind: 'text' } }
				},
				'x-menagerist': { highlights: { card: [{ key: 'signed_on' }, { key: 'position' }] } }
			}
		})}`
	);
	for (const [name, label, reverse] of [
		['on', 'On', 'Signatures'],
		['at', 'At', 'Hosted'],
		['by', 'Signed by', 'Signed']
	]) {
		made.push(
			`/api/v1/edge-types/${await create('edge-types', { slug: slug(name), label, reverse_label: reverse })}`
		);
	}
	const poster = await makeItem(request, `Chronicle Drive poster ${word}`);
	const con = await makeItem(request, `Harbour Comic Con ${word}`);
	for (const [person, when, position] of [
		['Tobias Wren', '2018-05-19', 'Top left'],
		['Raymond Ashby', '2019-09-14', 'Centre']
	]) {
		const signature = await makeItem(request, `${person} on the poster ${word}`, slug('signature'));
		const filled = await request.patch(`/api/v1/nodes/${signature.id}`, {
			data: { attributes: { signed_on: when, position } }
		});
		expect(filled.ok(), await filled.text()).toBeTruthy();
		const who = await makeItem(request, `${person} ${word}`);
		for (const [type, target] of [
			['on', poster.id],
			['by', who.id],
			['at', con.id]
		]) {
			await create('edges', { source_id: signature.id, target_id: target, type: slug(type) });
		}
	}

	await page.goto(`/items/${poster.id}`);
	const card = page.getByTestId('item-timeline');
	await card.getByRole('checkbox', { name: 'Dates of connected items' }).click();
	const events = card.locator('ol').getByRole('listitem');
	await expect(events).toHaveCount(2);
	const first = events.first();
	await expect(first.getByTestId('event-connections')).toHaveText(
		new RegExp(`At\\s+Harbour Comic Con ${word}\\s*·\\s*Signed by\\s+Tobias Wren ${word}`)
	);
	await expect(first).toContainText('Top left');
	await shoot(page, 'details', 'item-timeline');
	await first.getByRole('link', { name: `Harbour Comic Con ${word}` }).focus();

	// Fewer, chosen in the menu, and remembered.
	await card.getByRole('button', { name: 'Details' }).click();
	const menu = page.getByRole('menu');
	await menu.getByRole('menuitemcheckbox', { name: 'At' }).click();
	await page.keyboard.press('Escape');
	await expect(first.getByTestId('event-connections')).toHaveText(
		new RegExp(`^\\s*Signed by\\s+Tobias Wren ${word}\\s*$`)
	);
	await page.reload();
	await expect(events.first().getByTestId('event-connections')).not.toContainText('Harbour');
	await card.getByRole('button', { name: 'Details' }).click();
	await expect(menu.getByRole('menuitemcheckbox', { name: 'At' })).not.toBeChecked();
	await menu.getByRole('menuitemcheckbox', { name: 'At' }).click();
	await expect(events.first().getByTestId('event-connections')).toContainText('Harbour');
});

test('timeline: split into lanes by who signed', async ({ page, request }) => {
	const word = `lane${Date.now()}`;
	const { slug } = await signedPoster(request, word);
	await page.goto(`/explore/timeline?q=${word}`);
	const line = page.getByRole('status').filter({ hasText: /^\s*\d+ dates?( in .+)?\s*$/ });
	await expect(line).toHaveText('3 dates');

	await page.getByRole('combobox', { name: 'Lanes' }).selectOption(`related:signed-${slug}:out`);
	await expect(page).toHaveURL(new RegExp(`lanes=related(:|%3A)signed-${slug}`));
	const lanes = page.getByTestId('timeline-lanes');
	await expect(lanes.getByRole('columnheader')).toHaveText([
		'Period',
		new RegExp(`^\\s*Ridley Scott ${word}\\s*2 dates\\s*$`),
		new RegExp(`^\\s*Sigourney Weaver ${word}\\s*2 dates\\s*$`)
	]);
	// The printing is under both who signed; each signature under its signer alone.
	const printing = lanes.getByRole('listitem').filter({ hasText: 'Printed' });
	await expect(printing).toHaveCount(2);
	await expect(printing.first()).toContainText(`Also under Sigourney Weaver ${word}`);
	await expect(lanes.getByRole('rowheader')).toHaveText(['2023', '2019', '1979']);
	// A phone shows one lane at a time, so there is no grid to scroll to there.
	await lanes.scrollIntoViewIfNeeded();
	await shoot(page, 'lanes');

	// One lane of its own, the other in Everything else.
	await page.getByRole('button', { name: 'Lane options' }).click();
	const options = page.getByRole('dialog', { name: 'Lane options' });
	await options.getByRole('combobox', { name: 'Most lanes' }).selectOption('1');
	await expect(lanes.getByRole('columnheader')).toHaveText([
		'Period',
		/Ridley Scott/,
		/^\s*Everything else\s*1 more lane\s*$/
	]);
	await shoot(page, 'lane-options');
	await options.getByRole('button', { name: 'Done' }).click();
	await expect(page).toHaveURL(/lane-most=1/);

	// Along time, a band each, and a dot goes to its dates.
	await page.getByRole('button', { name: 'Lane options' }).click();
	await options.getByRole('combobox', { name: 'Show lanes' }).selectOption('bands');
	await options.getByRole('button', { name: 'Done' }).click();
	await expect(page).toHaveURL(/lane-layout=bands/);
	const bands = page.getByRole('list', { name: 'Lanes along time' }).getByRole('listitem');
	await expect(bands).toHaveText([
		new RegExp(`^\\s*Ridley Scott ${word}\\s*2 dates\\s*$`),
		/^\s*Everything else\s*2 dates · 1 more lane\s*$/
	]);
	await expect(page.getByRole('list', { name: 'Dates by period' })).toHaveCount(0);
	await page.getByTestId('timeline-bands').scrollIntoViewIfNeeded();
	await shoot(page, 'bands');
	const signed = bands.first().getByRole('button', { name: /2010s: 1 date$/ });
	await signed.click();
	await expect(line).toHaveText('1 date in the 2010s');
	await expect(page.locator('ol').getByRole('listitem')).toHaveText([/Signed by\s+Ridley Scott/]);
	await expect(signed).toHaveAttribute('aria-pressed', 'true');
	// Pressed again, it goes back to every date.
	await signed.click();
	await expect(line).toHaveText('3 dates');
	await expect(page).not.toHaveURL(/period=/);
	// Zoomed in, a year is told apart from the next.
	await expect(bands.first().getByRole('button', { name: /, 2019: 1 date$/ })).toHaveCount(0);
	await page.getByRole('button', { name: 'Zoom in' }).click();
	await page.getByRole('button', { name: 'Zoom in' }).click();
	await expect(bands.first().getByRole('button', { name: /, 2019: 1 date$/ })).toBeVisible();

	// One at a time, as a phone shows them, kept to the lane chosen.
	await page.setViewportSize({ width: 390, height: 844 });
	await expect(lanes).toHaveCount(0);
	const picker = page.getByRole('combobox', { name: 'Lane', exact: true });
	await picker.selectOption({ label: 'Everything else' });
	await expect(line).toHaveText('2 dates');
	const events = page.locator('ol').getByRole('listitem');
	await expect(events).toHaveCount(2);
	await expect(events.first().getByTestId('event-lanes')).toHaveText(
		`Under Sigourney Weaver ${word}`
	);
	await expect(events.last().getByTestId('event-lanes')).toHaveText(
		`Under Ridley Scott ${word}, Sigourney Weaver ${word}`
	);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/one-lane-phone.png` });
	await page.setViewportSize({ width: 1280, height: 720 });

	// Saved, it opens in its lanes.
	await page.getByRole('button', { name: 'Save view' }).click();
	const dialog = page.getByRole('dialog', { name: 'Save view' });
	await dialog.getByRole('textbox', { name: 'Name' }).fill(`Lanes ${word}`);
	await dialog.getByRole('button', { name: 'Save view' }).click();
	await expect(page).toHaveURL(new RegExp(`/explore/views/lanes-${word}$`));
	made.push(`/api/v1/views/lanes-${word}`);
	await page.reload();
	await expect(bands).toHaveText([/Ridley Scott/, /Everything else/]);

	// Lanes that cannot be made, as by a date, leave the dates there and can be turned off.
	await page.goto(`/explore/timeline?q=${word}&lanes=field:${slug}:printed&lane-layout=bands`);
	await expect(
		page.getByRole('alert').filter({ hasText: "These lanes can't be shown" })
	).toBeVisible();
	await expect(line).toHaveText('3 dates');
	// Along time, with no bands to draw, the period bars stay.
	await expect(page.getByRole('list', { name: 'Dates by period' })).toBeVisible();
	await page.getByRole('button', { name: 'No lanes' }).click();
	await expect(page).not.toHaveURL(/lanes=/);
});
