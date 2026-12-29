import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page } from './fixtures';
import { listAll, ownedData, uniqueName } from './helpers';
import { storedZip } from './stored-zip';

const PHOTO = fileURLToPath(new URL('./assets/cover-landscape.jpg', import.meta.url));

const { makeItemType, cleanUp } = ownedData();
let prefix = '';

test.afterEach(async ({ request }) => {
	if (!prefix) return cleanUp(request);
	const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	for (const node of nodes.filter((n) => n.name.startsWith(prefix))) {
		await request.delete(`/api/v1/nodes/${node.id}`);
	}
	await cleanUp(request);
});

async function shoot(page: Page, name: string) {
	const shots = process.env.SHOTS_DIR;
	if (!shots) return;
	await page.screenshot({ path: `${shots}/${name}-desktop.png`, fullPage: true });
	await page.setViewportSize({ width: 390, height: 800 });
	await page.screenshot({ path: `${shots}/${name}-phone.png`, fullPage: true });
	await page.setViewportSize({ width: 1280, height: 720 });
}

/** A CSV zipped with its pictures fills covers, files and picture fields (#554). */
test('a CSV zipped with its pictures brings them in, once', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Disc'));
	const res = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: {
			attributes_schema: {
				type: 'object',
				properties: {
					code: { title: 'Code', type: 'string', 'x-menagerist': { kind: 'text' } },
					scans: { title: 'Scans', type: 'null', 'x-menagerist': { kind: 'media' } }
				}
			}
		}
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	prefix = uniqueName('Pic').replace(/\W+/g, '');
	const picture = await readFile(PHOTO);
	const rows = [
		'Title,Code,Cover,Files,Scans',
		`${prefix} Alien,A1,SLEEVE.jpg,notes.txt,back.jpg`,
		`${prefix} Brazil,B1,brazil.jpg,,`
	];
	const members = {
		'discs/discs.csv': Buffer.from(rows.join('\n') + '\n'),
		'discs/photos/sleeve.jpg': picture,
		// One more byte, so it is another file.
		'discs/photos/back.jpg': Buffer.concat([picture, Buffer.from([0])]),
		'discs/notes.txt': Buffer.from('Bought in 1979.'),
		'discs/spare.txt': Buffer.from('Not named by any row.')
	};

	async function preview(buffer: Buffer) {
		await page.goto('/items/import');
		await page
			.locator('input[type=file]')
			.setInputFiles({ name: 'discs.zip', mimeType: 'application/zip', buffer });
		// Only the server can tell which kind of zip it is, so the type is asked for after that.
		await expect(page.getByRole('combobox', { name: 'Item type' })).toHaveCount(0);
		await page.getByRole('button', { name: 'Next' }).click();
		await expect(page.getByText('This zip has a CSV and its pictures.')).toBeVisible();
		await page.getByRole('combobox', { name: 'Item type' }).click();
		await page.getByPlaceholder('Search item types…').fill(type.label);
		await page.getByRole('option', { name: new RegExp(type.label) }).click();
		await page.getByRole('button', { name: 'Next' }).click();

		await expect(page.getByLabel('Cover', { exact: true })).toHaveValue('$cover');
		await expect(page.getByLabel('Files', { exact: true })).toHaveValue('$files');
		await expect(page.getByLabel('Scans', { exact: true })).toHaveValue('scans');
		await page.getByLabel('Recognise rows already imported by').selectOption('Code');
	}

	await preview(storedZip(members));
	await shoot(page, 'match');
	await page.getByRole('button', { name: 'Preview' }).click();
	const pictures = page.getByRole('region', { name: 'Pictures and files' });
	await expect(pictures).toContainText('The rows name 3 pictures and files from the zip');
	await expect(pictures).toContainText('1 other file in it is not named by any row');
	await expect(pictures).toContainText('Row 3, Cover: brazil.jpg · it is not in the zip');
	await shoot(page, 'preview');

	await page.getByRole('button', { name: 'Add 2 items' }).click();
	const left = page.getByRole('region', { name: 'Files left out' });
	await expect(left).toContainText('brazil.jpg', { timeout: 60_000 });
	await expect(page.getByText('Added 2 items, with 3 pictures and files.')).toBeVisible();
	await shoot(page, 'result');

	const found = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
	/** An item's files: name, cover or not, and the picture field each is in. */
	async function filesOf(name: string) {
		const { id } = found.find((n) => n.name === `${prefix} ${name}`)!;
		const listed = await (await request.get(`/api/v1/nodes/${id}/media`)).json();
		return (
			listed as { filename: string; attribute_key: string | null; field_key: string | null }[]
		)
			.map((f) => [f.filename, f.attribute_key, f.field_key])
			.sort();
	}
	const alien = [
		['back.jpg', null, 'scans'],
		['notes.txt', null, null],
		['sleeve.jpg', 'cover', null]
	];
	expect(await filesOf('Alien')).toEqual(alien);
	expect(await filesOf('Brazil')).toEqual([]);

	// Again with the missing picture: the rows are recognised, and only that is added.
	const brazil = Buffer.concat([picture, Buffer.from([0, 0])]);
	await preview(storedZip({ ...members, 'discs/brazil.jpg': brazil }));
	await page.getByRole('button', { name: 'Preview' }).click();
	await expect(pictures).toContainText('A file an item already has is not added again');
	await shoot(page, 'again');
	await page.getByRole('button', { name: 'Add any new pictures and files' }).click();
	await expect(page).toHaveURL(/\/items$/, { timeout: 60_000 });
	await expect(page.getByText('Added 1 picture or file')).toBeVisible();
	expect(await filesOf('Alien')).toEqual(alien);
	expect(await filesOf('Brazil')).toEqual([['brazil.jpg', 'cover', null]]);
	await shoot(page, 'items');
});

test('an item type chosen for an earlier file is shown again for a zip', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	const table = Buffer.from('Title\nAlien\n');
	const input = page.locator('input[type=file]');
	const picker = page.getByRole('combobox', { name: 'Item type' });
	await page.goto('/items/import');
	await input.setInputFiles({ name: 'books.csv', mimeType: 'text/csv', buffer: table });
	await picker.click();
	await page.getByPlaceholder('Search item types…').fill(type.label);
	await page.getByRole('option', { name: new RegExp(type.label) }).click();

	const buffer = storedZip({ 'discs.csv': table });
	await input.setInputFiles({ name: 'discs.zip', mimeType: 'application/zip', buffer });
	await expect(picker).toHaveCount(0);
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(picker).toContainText(type.label);
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page.getByText('The zip has no pictures or files beside the CSV.')).toBeVisible();
});

test('a zip of a spreadsheet that is not a CSV says what to do', async ({ page }) => {
	await page.goto('/items/import');
	await page.locator('input[type=file]').setInputFiles({
		name: 'discs.zip',
		mimeType: 'application/zip',
		buffer: storedZip({ 'discs.xlsx': Buffer.from('x') })
	});
	await page.getByRole('button', { name: 'Next' }).click();
	await expect(page.getByRole('alert')).toContainText('save it as a CSV first');
});

/** A CSV on its own may give its pictures as web addresses, fetched when it runs (#1705). */
test('a CSV with web addresses says how many files it fetches', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Pop'));
	prefix = uniqueName('Web').replace(/\W+/g, '');
	const rows = [
		'Title,Cover,Files',
		`${prefix} Groot,https://example.com/pops/groot.jpg,https://example.com/pops/groot-box.pdf`,
		`${prefix} Baby Yoda,https://example.com/pops/grogu.jpg,`
	];
	await page.goto('/items/import');
	await page.locator('input[type=file]').setInputFiles({
		name: 'pops.csv',
		mimeType: 'text/csv',
		buffer: Buffer.from(rows.join('\n') + '\n')
	});
	await page.getByRole('combobox', { name: 'Item type' }).click();
	await page.getByPlaceholder('Search item types…').fill(type.label);
	await page.getByRole('option', { name: new RegExp(type.label) }).click();
	await page.getByRole('button', { name: 'Next' }).click();

	await expect(page.getByLabel('Cover', { exact: true })).toHaveValue('$cover');
	await expect(page.getByLabel('Files', { exact: true })).toHaveValue('$files');
	await page.getByRole('button', { name: 'Preview' }).click();

	const pictures = page.getByRole('region', { name: 'Pictures and files' });
	await expect(pictures).toContainText(
		'3 pictures and files are fetched from their web addresses when the import runs.'
	);
	await expect(pictures).not.toContainText('No row names a file in the zip');
	await shoot(page, 'web-addresses');
});
