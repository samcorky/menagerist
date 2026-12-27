import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { listAll, ownedData, uniqueName } from './helpers';

/**
 * Saved column mappings (#557): a CSV that fits one picks its item type and is matched by it,
 * a mapping is saved from the preview, and one is deleted with Undo.
 */
const { makeItemType, cleanUp } = ownedData();

let prefix = '';
const mappingIds: string[] = [];

test.afterEach(async ({ request }) => {
	const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	for (const node of nodes.filter((n) => prefix && n.name.startsWith(prefix))) {
		await request.delete(`/api/v1/nodes/${node.id}`);
	}
	const mappings = await listAll<{ id: string; name: string }>(request, '/api/v1/imports/mappings');
	for (const mapping of mappings.filter((m) => prefix && m.name.startsWith(prefix))) {
		await request.delete(`/api/v1/imports/mappings/${mapping.id}`);
	}
	mappingIds.splice(0);
	await cleanUp(request);
});

const SCHEMA = {
	type: 'object',
	properties: {
		position: { title: 'Position', type: 'string', 'x-menagerist': { kind: 'text' } }
	}
};

async function makeType(request: APIRequestContext) {
	const type = await makeItemType(request, uniqueName('Autograph'));
	const res = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { attributes_schema: SCHEMA }
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	return type;
}

async function saveMapping(request: APIRequestContext, itemType: string, name: string) {
	const res = await request.post('/api/v1/imports/mappings', {
		data: {
			name,
			item_type: itemType,
			settings: {
				mapping: [
					{ column: 'Signed item', target: 'name' },
					{ column: 'Where', target: 'position' }
				]
			}
		}
	});
	expect(res.status(), await res.text()).toBe(201);
	return ((await res.json()) as { id: string }).id;
}

// Headers no field is named after, so only a saved mapping matches them.
function csv(rows: string[]) {
	return {
		name: 'autographs.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(['Signed item,Where', ...rows].join('\n') + '\n')
	};
}

async function openImport(page: Page) {
	// The page asks whether any mapping is saved; a file chosen before the answer is not tried.
	const asked = page.waitForResponse((r) => r.url().includes('/api/v1/imports/mappings'));
	await page.goto('/items/import');
	await asked;
}

async function shot(page: Page, file: string) {
	const dir = process.env.SHOTS_DIR;
	if (!dir) return;
	await page.waitForTimeout(500);
	await page.screenshot({ path: `${dir}/${file}.png` });
}

test('a file a saved mapping fits picks its type and is matched by it', async ({
	page,
	request
}) => {
	const type = await makeType(request);
	prefix = uniqueName('Map').replace(/\W+/g, '');
	await saveMapping(request, type.slug, `${prefix} Signings sheet`);

	await openImport(page);
	await page
		.locator('input[type=file]')
		.setInputFiles(csv([`${prefix}A,cover`, `${prefix}B,back`]));

	await expect(
		page.getByText(`Your “${prefix} Signings sheet” mapping fits this file`)
	).toBeVisible();
	await expect(page.getByRole('combobox', { name: 'Item type' })).toContainText(type.label);
	await page.getByRole('button', { name: 'Next' }).click();

	await expect(page.getByText(`Using your “${prefix} Signings sheet” mapping`)).toBeVisible();
	await expect(page.getByLabel('Signed item')).toHaveValue('name');
	await expect(page.getByLabel('Where')).toHaveValue('position');
	await shot(page, 'saved-mapping-in-use-desktop');
	await page.setViewportSize({ width: 390, height: 844 });
	await shot(page, 'saved-mapping-in-use-phone');
	await page.setViewportSize({ width: 1280, height: 720 });

	// Turned off, the columns go back to being matched by their names: not at all, here.
	await page.getByLabel('Saved mapping').selectOption('');
	await expect(page.getByLabel('Signed item')).toHaveValue('');
	await page.getByLabel('Saved mapping').selectOption({ label: `${prefix} Signings sheet` });
	await expect(page.getByLabel('Signed item')).toHaveValue('name');

	// Saved again from the preview under another name, then the items are added.
	await page.getByRole('button', { name: 'Preview' }).click();
	await page.getByRole('button', { name: 'Save this mapping…' }).click();
	await expect(page.getByLabel('Mapping name')).toHaveValue(`${prefix} Signings sheet`);
	await expect(page.getByRole('button', { name: 'Replace' })).toBeVisible();
	await page.getByLabel('Mapping name').fill(`${prefix} Copy`);
	await shot(page, 'saved-mapping-save-desktop');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText(`Saved “${prefix} Copy”`)).toBeVisible();
	await page.getByRole('button', { name: 'Add 2 items' }).click();
	await expect(page).toHaveURL(/\/items$/);

	const mappings = await listAll<{ name: string; item_type: string }>(
		request,
		'/api/v1/imports/mappings'
	);
	expect(
		mappings
			.filter((m) => m.name.startsWith(prefix))
			.map((m) => m.name)
			.sort()
	).toEqual([`${prefix} Copy`, `${prefix} Signings sheet`]);
});

test('a saved mapping is deleted with Undo', async ({ page, request }) => {
	const type = await makeType(request);
	prefix = uniqueName('Map').replace(/\W+/g, '');
	const id = await saveMapping(request, type.slug, `${prefix} Old sheet`);

	await openImport(page);
	await page.locator('input[type=file]').setInputFiles(csv([`${prefix}A,cover`]));
	await expect(page.getByText(`Your “${prefix} Old sheet” mapping fits this file`)).toBeVisible();
	await page.getByRole('button', { name: 'Next' }).click();

	await page.getByRole('button', { name: 'Delete' }).click();
	await expect(page.getByLabel('Signed item')).toHaveValue('');
	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(page.getByLabel('Saved mapping')).toContainText(`${prefix} Old sheet`);

	await page.getByLabel('Saved mapping').selectOption({ label: `${prefix} Old sheet` });
	await page.getByRole('button', { name: 'Delete' }).click();
	await expect(page.getByLabel('Saved mapping')).toBeHidden();
	await expect
		.poll(async () => (await request.get(`/api/v1/imports/mappings/${id}`)).status(), {
			timeout: 10_000
		})
		.toBe(404);
});
