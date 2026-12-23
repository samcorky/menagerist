import { expect, test } from './fixtures';
import { uniqueName } from './helpers';

/**
 * The Items toolbar has a sort control (#592). It writes the same sort the Filters dialog
 * edits, which lives in the address, so a link, a reload or Back keeps the order.
 */
test('the Items list can be put in the order a person picks, and keeps it on reload', async ({
	page,
	request
}, testInfo) => {
	test.setTimeout(120_000);
	const prefix = uniqueName('Sortable').replace(/\W+/g, '');
	const names = ['zebra', 'apple', 'mango'].map((word) => `${prefix} ${word}`);
	const ids: string[] = [];
	try {
		// Made in this order, so oldest first is zebra, apple, mango.
		for (const name of names) {
			const res = await request.post('/api/v1/nodes', { data: { name } });
			expect(res.status(), await res.text()).toBe(201);
			ids.push(((await res.json()) as { id: string }).id);
		}

		await page.goto('/items');
		await page.getByPlaceholder('Search your items…').fill(prefix);
		const sort = page.getByLabel('Sort by');
		const rows = page.getByRole('link').filter({ hasText: prefix });
		const order = async () =>
			(await rows.allInnerTexts()).map((text) => names.findIndex((name) => text.includes(name)));
		const expectOrder = async (words: string[]) => {
			await expect
				.poll(order)
				.toEqual(words.map((word) => names.findIndex((name) => name.endsWith(word))));
		};

		// All three match alike, so the best-match order they are searched in is creation order.
		await expectOrder(['zebra', 'apple', 'mango']);
		await expect(sort).toHaveValue('best');

		await sort.selectOption({ label: 'Newest first' });
		await expectOrder(['mango', 'apple', 'zebra']);
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/items-sort-${testInfo.project.name}.png` });

		await sort.selectOption({ label: 'Name A to Z' });
		await expectOrder(['apple', 'mango', 'zebra']);

		await sort.selectOption({ label: 'Name Z to A' });
		await expectOrder(['zebra', 'mango', 'apple']);

		// The order is in the address, so a reload keeps it and the control shows it.
		await page.reload();
		await expect(sort).toHaveValue('name-desc');
		await expectOrder(['zebra', 'mango', 'apple']);

		await sort.selectOption({ label: 'Best match' });
		await expectOrder(['zebra', 'apple', 'mango']);
	} finally {
		for (const id of ids) await request.delete(`/api/v1/nodes/${id}`);
	}
});

/**
 * On a phone the toolbar fits two rows (#819): the search box beside the view toggle, then
 * Filters, Sort and Select, so the list starts higher up the screen.
 */
test('the Items toolbar is two rows on a phone', async ({ page, request }, testInfo) => {
	const name = uniqueName('Toolbar');
	const res = await request.post('/api/v1/nodes', { data: { name } });
	expect(res.status(), await res.text()).toBe(201);
	const id = ((await res.json()) as { id: string }).id;
	try {
		await page.setViewportSize({ width: 390, height: 800 });
		await page.goto('/items');
		const search = page.getByPlaceholder('Search your items…');
		const toggle = page.getByRole('button', { name: 'List view' });
		const filters = page.getByRole('button', { name: /^Filters/ });
		const sort = page.getByLabel('Sort by');
		const select = page.getByRole('button', { name: 'Select', exact: true });
		await expect(select).toBeVisible();

		const top = async (locator: typeof search) => Math.round((await locator.boundingBox())!.y);
		const first = [await top(search), await top(toggle)];
		const second = [await top(filters), await top(sort), await top(select)];
		// Each row's controls sit level with one another, and the second row is below the first.
		expect(Math.max(...first) - Math.min(...first)).toBeLessThan(12);
		expect(Math.max(...second) - Math.min(...second)).toBeLessThan(12);
		expect(Math.min(...second)).toBeGreaterThan(Math.max(...first));
		// Touch targets stay at 44px.
		for (const control of [filters, sort, select]) {
			expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(43);
		}
		await page.screenshot({ path: testInfo.outputPath('items-toolbar-phone.png') });
	} finally {
		await request.delete(`/api/v1/nodes/${id}`);
	}
	void name;
});
