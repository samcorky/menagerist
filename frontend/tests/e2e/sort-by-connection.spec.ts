import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Items sort by a field of their connections, such as when each was signed (#137). */
const { cleanUp } = ownedData();
const itemIds: string[] = [];
const edgeTypeIds: string[] = [];
const nodeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
	for (const id of nodeTypeIds.splice(0)) await request.delete(`/api/v1/node-types/${id}`);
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
	// Two signers of a type with a birth date, so items also sort by when their signer was born.
	const personLabel = uniqueName('Person');
	const personSlug = personLabel.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	const personType = await request.post('/api/v1/node-types', {
		data: {
			slug: personSlug,
			label: personLabel,
			attributes_schema: {
				type: 'object',
				properties: { born: { title: 'Born', type: 'string', format: 'date' } }
			}
		}
	});
	expect(personType.status(), await personType.text()).toBe(201);
	nodeTypeIds.push(((await personType.json()) as { id: string }).id);
	const person = async (name: string, born: string) => {
		const res = await request.post('/api/v1/nodes', {
			data: { name, type: personSlug, attributes: { born } }
		});
		expect(res.status(), await res.text()).toBe(201);
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const signer = await person(uniqueName('Author'), '1960-01-01');
	const elder = await person(uniqueName('Elder'), '1940-01-01');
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
	// The shirt was also signed by someone born earlier.
	const shirtId = itemIds[itemIds.length - 2];
	const also = await request.post('/api/v1/edges', {
		data: { source_id: shirtId, target_id: elder, type: slug, attributes: {} }
	});
	expect(also.status(), await also.text()).toBe(201);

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

	// By the signer's birth date: the shirt's elder signer was born first.
	await page.getByRole('button', { name: /^Filters/ }).click();
	await dialog.getByRole('combobox', { name: 'Sort by' }).click();
	await page.getByPlaceholder('Search fields…').fill('Born');
	if (shots) await page.screenshot({ path: `${shots}/sort-by-linked-desktop.png` });
	// The person's own Born is offered too; the signer's is under the connection type.
	await page.getByRole('option', { name: 'Born', exact: true }).last().click();
	await expect(dialog.getByRole('combobox', { name: 'Sort by' })).toContainText(
		`${label} › ${personLabel} › Born`
	);
	await dialog.getByLabel('Sort direction').selectOption({ label: 'Ascending' });
	await expectOrder(['shirt', 'poster', 'book', 'mug']);
	await dialog.getByRole('button', { name: 'Done' }).click();

	if (shots) {
		await expect(dialog).toBeHidden();
		await page.setViewportSize({ width: 390, height: 780 });
		await expect(rows.first()).toBeVisible();
		await page.screenshot({ path: `${shots}/sort-by-connection-phone.png` });
	}
});
