import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeCollection, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

/**
 * A search on the Items page puts the best match first (#1606): a name that is what you typed,
 * then one that starts with it, then a word that does, then one that holds it, then a description
 * that mentions it. Choosing another order is honoured, and clearing the search brings back
 * "Oldest first".
 */
test('a search lists the best match first, and gives way to a sort the person picks', async ({
	page,
	request
}) => {
	test.setTimeout(120_000);
	const word = uniqueName('Hobbit').replace(/\W+/g, '').toLowerCase();
	// Made worst first, so creation order is the opposite of the ranking.
	const items = [
		{ name: 'Notes', description: `About the ${word}` },
		{ name: `Un${word}` },
		{ name: `The Big ${word}` },
		{ name: `${word} and more` },
		{ name: word }
	];
	const ids: string[] = [];
	try {
		for (const data of items) {
			const res = await request.post('/api/v1/nodes', { data });
			expect(res.status(), await res.text()).toBe(201);
			ids.push(((await res.json()) as { id: string }).id);
		}

		await page.goto('/items');
		await expect(page.getByLabel('Sort by')).toHaveValue('oldest');
		await page.getByPlaceholder('Search your items…').fill(word);

		const sort = page.getByLabel('Sort by');
		await expect(sort).toHaveValue('best');
		const rows = page.getByRole('link').filter({ hasText: /Notes|hobbit/i });
		const names = async () =>
			(await rows.allInnerTexts()).map((text) => text.split('\n')[0].trim().toLowerCase());
		await expect
			.poll(names)
			.toEqual([word, `${word} and more`, `the big ${word}`, `un${word}`, 'notes']);

		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await page.screenshot({ path: `${shots}/best-match-desktop.png` });
			await page.setViewportSize({ width: 390, height: 800 });
			await expect(sort).toBeVisible();
			await page.screenshot({ path: `${shots}/best-match-phone.png` });
			await page.setViewportSize({ width: 1280, height: 720 });
		}

		// An order the person picks wins over the ranking.
		await sort.selectOption({ label: 'Name A to Z' });
		await expect
			.poll(names)
			.toEqual(['notes', `the big ${word}`, `un${word}`, word, `${word} and more`].sort());

		// Clearing the search gives the plain list, and its usual first choice, back.
		await sort.selectOption({ label: 'Best match' });
		await page.getByPlaceholder('Search your items…').fill('');
		await expect(sort).toHaveValue('oldest');
	} finally {
		for (const id of ids) await request.delete(`/api/v1/nodes/${id}`);
	}
});

test('a typo still finds the name, below the names that hold the text', async ({
	page,
	request
}) => {
	test.setTimeout(120_000);
	const letters = uniqueName('x')
		.replace(/\d/g, (digit) => 'abcdefghij'[Number(digit)])
		.replace(/\W+/g, '')
		.toLowerCase();
	const word = `hobbit${letters}`;
	// One letter wrong, in the middle of the word.
	const typo = `${word.slice(0, 5)}x${word.slice(6)}`;
	const ids: string[] = [];
	try {
		for (const name of [`The ${word}`, `${typo} Guide`, 'Notes']) {
			const res = await request.post('/api/v1/nodes', { data: { name } });
			expect(res.status(), await res.text()).toBe(201);
			ids.push(((await res.json()) as { id: string }).id);
		}

		await page.goto('/items');
		await page.getByPlaceholder('Search your items…').fill(typo);

		const rows = page.getByRole('link').filter({ hasText: /hobbi/ });
		await expect(page.getByLabel('Sort by')).toHaveValue('best');
		// Said only of the results, so the rows are no longer the ones from before the search.
		await expect(page.getByText(`Close match for “${typo}”`)).toBeVisible();
		// The name holding the typed text comes first; the closer-spelt one follows.
		await expect.poll(async () => (await rows.allInnerTexts()).length).toBe(2);
		const texts = await rows.allInnerTexts();
		expect(texts[0]).toContain(`${typo} Guide`);
		expect(texts[1]).toContain(`The ${word}`);
		await expect(page.getByText('Notes', { exact: true })).toHaveCount(0);

		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await page.screenshot({ path: `${shots}/close-match-desktop.png` });
			await page.setViewportSize({ width: 390, height: 800 });
			await expect(page.getByText(`Close match for “${typo}”`)).toBeVisible();
			await page.screenshot({ path: `${shots}/close-match-phone.png` });
			await page.setViewportSize({ width: 1280, height: 720 });
		}
	} finally {
		for (const id of ids) await request.delete(`/api/v1/nodes/${id}`);
	}
});

test('a typo finds a collection by its name too', async ({ page, request }) => {
	const letters = uniqueName('x')
		.replace(/\d/g, (digit) => 'abcdefghij'[Number(digit)])
		.replace(/\W+/g, '')
		.toLowerCase();
	const word = `cassette${letters}`;
	const typo = `${word.slice(0, 4)}x${word.slice(5)}`;
	const made = await makeCollection(request, `${word} tapes`);
	await makeCollection(request, 'Vinyl records');

	await page.goto('/collections');
	await page.getByPlaceholder('Search your collections…').fill(typo);

	await expect(page.getByRole('link', { name: made.name })).toBeVisible();
	await expect(page.getByText('Vinyl records')).toHaveCount(0);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/close-collection-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await expect(page.getByRole('link', { name: made.name })).toBeVisible();
		await page.screenshot({ path: `${shots}/close-collection-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('rows from before a search are not called a match while it is still running', async ({
	page,
	request
}) => {
	const name = uniqueName('Unrelated lamp');
	const res = await request.post('/api/v1/nodes', { data: { name } });
	expect(res.status(), await res.text()).toBe(201);
	const { id } = (await res.json()) as { id: string };
	let release: () => void = () => {};
	const held = new Promise<void>((resolve) => (release = resolve));
	try {
		// Found by name first: the plain list is oldest first, and other tests fill its first page.
		await page.goto(`/items?q=${encodeURIComponent(name)}`);
		const lamp = page.getByRole('link', { name });
		await expect(lamp).toBeVisible();
		await page.route('**/api/v1/nodes/search', async (route) => {
			await held;
			await route.continue();
		});

		const asked = page.waitForRequest('**/api/v1/nodes/search');
		await page.getByPlaceholder('Search your items…').fill('zeppelin');
		await asked;
		await expect(lamp).toBeVisible();
		await expect(page.getByText('Close match for “zeppelin”')).toHaveCount(0);

		release();
		await expect(lamp).toHaveCount(0);
	} finally {
		release();
		await request.delete(`/api/v1/nodes/${id}`);
	}
});

test('text too long to search a smart collection is not said to match', async ({
	page,
	request
}) => {
	const name = uniqueName('Unrelated kettle');
	const node = await request.post('/api/v1/nodes', { data: { name } });
	expect(node.status(), await node.text()).toBe(201);
	const collection = await request.post('/api/v1/collections', {
		data: {
			name: uniqueName('Kettles'),
			definition: { v: 1, where: { op: 'and', children: [{ kind: 'text', q: name }] }, sort: [] }
		}
	});
	expect(collection.status(), await collection.text()).toBe(201);
	const { id } = (await collection.json()) as { id: string };
	try {
		await page.goto(`/collections/${id}?q=${encodeURIComponent('zeppelin '.repeat(25).trim())}`);
		await expect(page.getByRole('link', { name })).toBeVisible();
		await expect(page.getByText(/Close match for/)).toHaveCount(0);
	} finally {
		await request.delete(`/api/v1/collections/${id}`);
		await request.delete(`/api/v1/nodes/${((await node.json()) as { id: string }).id}`);
	}
});
