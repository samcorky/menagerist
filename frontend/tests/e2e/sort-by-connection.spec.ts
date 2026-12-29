import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Items sort by a field of their connections, such as when each was signed (#137). */
const { cleanUp } = ownedData();
const itemIds: string[] = [];
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	await cleanUp(request);
});

test('signatures sort by the date they were signed', async ({ page, request }) => {
	test.setTimeout(120_000);
	const label = uniqueName('Signed by');
	const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug,
			label,
			directional: true,
			attributes_schema: {
				type: 'object',
				properties: { signed_on: { title: 'Date signed', type: 'string', format: 'date' } }
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	edgeTypeIds.push(((await made.json()) as { id: string }).id);

	const prefix = uniqueName('Signature').replace(/\W+/g, '');
	const item = async (name: string) => {
		const res = await request.post('/api/v1/nodes', { data: { name } });
		expect(res.status(), await res.text()).toBe(201);
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const signer = await item(uniqueName('Author'));
	const names = ['poster', 'book', 'shirt', 'mug'].map((word) => `${prefix} ${word}`);
	const signed: Record<string, string> = {
		poster: '2021-03-01',
		book: '2019-06-01',
		shirt: '2023-09-01'
	};
	for (const name of names) {
		const id = await item(name);
		const on = signed[name.split(' ')[1]];
		if (!on) continue;
		const res = await request.post('/api/v1/edges', {
			data: { source_id: id, target_id: signer, type: slug, attributes: { signed_on: on } }
		});
		expect(res.status(), await res.text()).toBe(201);
	}

	await page.goto('/items');
	await page.getByPlaceholder('Search your items…').fill(prefix);
	const rows = page.getByRole('link').filter({ hasText: prefix });
	const order = async () =>
		(await rows.allInnerTexts()).map((text) => names.findIndex((name) => text.includes(name)));
	const expectOrder = async (words: string[]) => {
		await expect
			.poll(order)
			.toEqual(words.map((word) => names.findIndex((name) => name.endsWith(word))));
	};
	await expectOrder(['poster', 'book', 'shirt', 'mug']);

	// Earliest signed first; the mug was never signed, so it comes last.
	await page.getByRole('button', { name: /^Filters/ }).click();
	const dialog = page.getByRole('dialog', { name: 'Filters' });
	await dialog.getByRole('combobox', { name: 'Sort by' }).click();
	await page.getByPlaceholder('Search fields…').fill('Date signed');
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/sort-by-connection-desktop.png` });
	await page.getByRole('option', { name: 'Date signed', exact: true }).click();
	await expect(dialog.getByRole('combobox', { name: 'Sort by' })).toContainText(
		`${label} › Date signed`
	);
	await expectOrder(['book', 'poster', 'shirt', 'mug']);

	// Latest signed first; still last without a date.
	await dialog.getByLabel('Sort direction').selectOption({ label: 'Descending' });
	await expectOrder(['shirt', 'poster', 'book', 'mug']);
	await dialog.getByRole('button', { name: 'Done' }).click();

	// The order is in the address, so a reload keeps it.
	await page.reload();
	await expectOrder(['shirt', 'poster', 'book', 'mug']);

	if (shots) {
		await page.setViewportSize({ width: 390, height: 780 });
		await expect(rows.first()).toBeVisible();
		await page.screenshot({ path: `${shots}/sort-by-connection-phone.png` });
	}
});
