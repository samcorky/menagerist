import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The "Enrich from" section of the item type editor: it is there when a type is created as well
 * as when one is edited, and having it does not make an untouched editor look changed.
 */
const { makeItemType, cleanUp } = ownedData();
const ENABLED = 'enrichment_open_library.enabled';
const TMDB_ENABLED = 'enrichment_tmdb.enabled';

test.beforeEach(async ({ request }) => {
	const on = await request.patch('/api/v1/settings/instance', {
		data: { values: { [ENABLED]: true, [TMDB_ENABLED]: true } }
	});
	expect(on.ok(), await on.text()).toBe(true);
});

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	await request.delete(`/api/v1/settings/instance/${ENABLED}`);
	await request.delete(`/api/v1/settings/instance/${TMDB_ENABLED}`);
});

test('a source can be chosen while a new item type is created', async ({ page, request }) => {
	const label = uniqueName('Book');
	await page.goto('/library/item-types');

	await page.getByRole('button', { name: 'New item type' }).click();
	const dialog = page.getByRole('dialog');
	await dialog.getByLabel('Name', { exact: true }).fill(label);
	await expect(dialog.getByTestId('enrich-from')).toBeVisible();
	await dialog.getByLabel('Enrich from').selectOption({ label: 'Open Library' });
	await expect(dialog.getByRole('button', { name: 'Remove Open Library' })).toBeVisible();
	await dialog.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();

	const types = await request.get('/api/v1/node-types', { params: { q: label } });
	const [created] = (await types.json()) as { id: string }[];
	const sources = await request.get(`/api/v1/enrichment/types/${created.id}/sources`);
	expect(((await sources.json()) as { provider: string }[]).map((s) => s.provider)).toEqual([
		'open_library'
	]);
	await request.delete(`/api/v1/node-types/${created.id}`);
});

test('closing an untouched editor of a type with a source does not ask to discard', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const set = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: { sources: [{ provider: 'open_library', kind: 'book' }] }
	});
	expect(set.ok(), await set.text()).toBe(true);
	await page.goto('/library/item-types');

	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByRole('button', { name: 'Remove Open Library' })).toBeVisible();
	await dialog.getByRole('button', { name: 'Cancel' }).click();

	await expect(dialog).toBeHidden();
	await expect(page.getByRole('group', { name: 'Discard changes?' })).toHaveCount(0);
});

test('the order of a types sources is chosen in the editor and kept', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Person'));
	const set = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: {
			sources: [
				{ provider: 'open_library', kind: 'author' },
				{ provider: 'tmdb', kind: 'person' }
			]
		}
	});
	expect(set.ok(), await set.text()).toBe(true);
	await page.goto('/library/item-types');

	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByRole('button', { name: 'Move Open Library up' })).toBeDisabled();
	await expect(dialog.getByRole('button', { name: 'Move TMDB down' })).toBeDisabled();
	await dialog.getByRole('button', { name: 'Move TMDB up' }).click();
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Item type updated')).toBeVisible();

	const saved = await request.get(`/api/v1/enrichment/types/${type.id}/sources`);
	expect(((await saved.json()) as { provider: string }[]).map((s) => s.provider)).toEqual([
		'tmdb',
		'open_library'
	]);
});

test('saved mappings are seen, changed and forgotten in the editor (#1154)', async ({
	page,
	request
}) => {
	const label = uniqueName('Mapped');
	const field = (title: string) => ({ type: 'string', title, 'x-menagerist': { kind: 'text' } });
	const made = await request.post('/api/v1/node-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			attributes_schema: {
				type: 'object',
				properties: { born: field('Born'), home: field('Home town'), gone: field('Gone') }
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const type = (await made.json()) as { id: string };
	const set = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: {
			sources: [
				{
					provider: 'open_library',
					kind: 'author',
					mapping: { birth_date: 'born', subjects: 'tags', old_value: 'gone' }
				}
			]
		}
	});
	expect(set.ok(), await set.text()).toBe(true);
	// The type loses a field one mapping points at.
	const trimmed = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: { born: field('Born'), home: field('Home town') }
			}
		}
	});
	expect(trimmed.ok(), await trimmed.text()).toBe(true);
	await page.goto('/library/item-types');

	await page
		.getByRole('listitem')
		.filter({ hasText: label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	await dialog.getByText('Saved mappings (3)').click();
	await expect(dialog.getByLabel('Where Old value goes')).toHaveValue('gone');
	await expect(dialog.getByText('No longer a field of this type')).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await dialog.getByText('Saved mappings (3)').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/mappings-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await dialog.getByLabel('Where Old value goes').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/mappings-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await dialog.getByLabel('Where Birth date goes').selectOption({ label: 'Home town' });
	await dialog.getByRole('button', { name: 'Forget where Subjects goes' }).click();
	await expect(dialog.getByText('Saved mappings (2)')).toBeVisible();
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Item type updated')).toBeVisible();

	const saved = await request.get(`/api/v1/enrichment/types/${type.id}/sources`);
	const [source] = (await saved.json()) as { mapping: Record<string, string> }[];
	expect(source.mapping).toEqual({ birth_date: 'home' });
	await request.delete(`/api/v1/node-types/${type.id}`);
});

test('a field takes its value from the source chosen for it', async ({ page, request }) => {
	const label = uniqueName('Ranked');
	const field = (title: string) => ({
		type: 'string',
		title,
		'x-menagerist': { kind: 'text' }
	});
	const made = await request.post('/api/v1/node-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			attributes_schema: {
				type: 'object',
				properties: { born: field('Born'), home: field('Home town') }
			}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const type = (await made.json()) as { id: string };
	const set = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: {
			sources: [
				{ provider: 'tmdb', kind: 'person', mapping: { birthday: 'born' } },
				{
					provider: 'open_library',
					kind: 'author',
					mapping: { birth_date: 'born', work: 'home' }
				}
			]
		}
	});
	expect(set.ok(), await set.text()).toBe(true);
	await page.goto('/library/item-types');
	await page
		.getByRole('listitem')
		.filter({ hasText: label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');

	// Only the field both sources send somewhere has a choice.
	const order = dialog.getByTestId('field-order');
	await expect(order.getByText('Home town')).toHaveCount(0);
	const born = order.getByLabel('Preferred source for Born');
	await expect(born).toHaveValue('');
	await born.selectOption({ label: 'Open Library' });
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await order.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/field-order-desktop.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await page.waitForTimeout(800);
		await order.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/field-order-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await dialog.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Item type updated')).toBeVisible();

	const saved = await request.get(`/api/v1/enrichment/types/${type.id}/sources`);
	const ranks = Object.fromEntries(
		((await saved.json()) as { provider: string; field_rank: Record<string, number> }[]).map(
			(s) => [s.provider, s.field_rank]
		)
	);
	expect(ranks).toEqual({ tmdb: {}, open_library: { born: 0 } });
	await request.delete(`/api/v1/node-types/${type.id}`);
});

test('a type can stop its cards showing a source picture, and a subtype follows it', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const set = await request.put(`/api/v1/enrichment/types/${type.id}/sources`, {
		data: { sources: [{ provider: 'open_library', kind: 'book' }] }
	});
	expect(set.ok(), await set.text()).toBe(true);
	await page.goto('/library/item-types');

	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	const box = dialog.getByRole('checkbox', { name: /Show a source's picture/ });
	await expect(box).toBeChecked();
	await box.click();
	await expect(box).not.toBeChecked();
	await dialog.getByRole('button', { name: /^Save/ }).click();
	await expect(dialog).toBeHidden();

	const saved = await request.get(`/api/v1/node-types/${type.id}`);
	const body = (await saved.json()) as {
		attributes_schema: { 'x-menagerist'?: { source_picture?: boolean } } | null;
	};
	expect(body.attributes_schema?.['x-menagerist']?.source_picture).toBe(false);

	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	await expect(
		page.getByRole('dialog').getByRole('checkbox', { name: /Show a source's picture/ })
	).not.toBeChecked();
});
