import { test, expect, type Page } from './fixtures';
import { listAll, ownedData, uniqueName } from './helpers';

const { makeItemType, cleanUp } = ownedData();
let prefix = '';

test.afterEach(async ({ request }) => {
	if (prefix) {
		const nodes = await listAll<{ id: string; name: string }>(request, '/api/v1/nodes');
		for (const node of nodes.filter((n) => n.name.startsWith(prefix))) {
			await request.delete(`/api/v1/nodes/${node.id}`);
		}
	}
	await cleanUp(request);
});

async function shoot(page: Page, name: string) {
	const shots = process.env.SHOTS_DIR;
	if (!shots) return;
	// Tall enough for the list under the file step, as the page scrolls inside the window.
	await page.setViewportSize({ width: 1280, height: 960 });
	await page.screenshot({ path: `${shots}/${name}-desktop.png`, fullPage: true });
	await page.setViewportSize({ width: 390, height: 1000 });
	await page.screenshot({ path: `${shots}/${name}-phone.png`, fullPage: true });
	await page.setViewportSize({ width: 1280, height: 720 });
}

/** An import is undone from the import page, and what was edited since stays (#237). */
test('an import is undone, keeps what was edited, and can be made again', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Disc'));
	prefix = uniqueName('Undo').replace(/\W+/g, '');
	const filename = `${prefix}.csv`;
	const names = ['Alien', 'Brazil', 'Dune'].map((name) => `${prefix} ${name}`);
	const buffer = Buffer.from(`Title\n${names.join('\n')}\n`);

	async function importFile(button: string) {
		await page.goto('/items/import');
		await page
			.locator('input[type=file]')
			.setInputFiles({ name: filename, mimeType: 'text/csv', buffer });
		await page.getByRole('combobox', { name: 'Item type' }).click();
		await page.getByPlaceholder('Search item types…').fill(type.label);
		await page.getByRole('option', { name: new RegExp(type.label) }).click();
		await page.getByRole('button', { name: 'Next' }).click();
		await page.getByLabel('Recognise rows already imported by').selectOption('Title');
		await page.getByRole('button', { name: 'Preview' }).click();
		await page.getByRole('button', { name: button }).click();
		await expect(page).toHaveURL(/\/items$/, { timeout: 60_000 });
	}
	const mine = async () =>
		(await listAll<{ id: string; name: string }>(request, '/api/v1/nodes')).filter((n) =>
			n.name.startsWith(prefix)
		);

	await importFile('Add 3 items');
	const dune = (await mine()).find((n) => n.name === names[2])!;
	const edited = await request.patch(`/api/v1/nodes/${dune.id}`, {
		data: { description: 'Signed' }
	});
	expect(edited.ok(), await edited.text()).toBeTruthy();

	await page.goto('/items/import');
	const row = page
		.getByRole('list', { name: 'Earlier imports' })
		.getByRole('listitem')
		.filter({ hasText: filename })
		.first();
	await expect(row).toContainText('Added 3 items');
	await row.getByRole('button', { name: `Undo the import of ${filename}` }).click();
	await expect(row).toContainText('3 items move to Recently deleted');
	await shoot(page, 'ask');
	await row.getByRole('button', { name: 'Undo import' }).click();
	await expect(row).toContainText('Undone: 2 items moved to Recently deleted', { timeout: 60_000 });
	await expect(row.getByRole('region', { name: 'Kept' })).toContainText('Item, changed since');
	await expect(row.getByRole('link', { name: names[2] })).toHaveAttribute(
		'href',
		new RegExp(dune.id)
	);
	await expect(row.getByRole('button', { name: /^Undo/ })).toHaveCount(0);
	await shoot(page, 'undone');
	expect((await mine()).map((n) => n.name)).toEqual([names[2]]);

	// The import has forgotten the rows it took back, so they are added again.
	await importFile('Add 2 items');
	expect((await mine()).map((n) => n.name).sort()).toEqual(names);
});
