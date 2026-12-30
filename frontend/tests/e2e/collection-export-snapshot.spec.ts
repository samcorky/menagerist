import { test, expect } from './fixtures';
import { confirmExport, ownedData, uniqueName } from './helpers';

/** A smart collection exports as its conditions or as what it holds now (#1663). */
const { makeCollection, makeItem, addToCollection, trackCollection, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('a smart collection defined by another collection exports as a snapshot', async ({
	page,
	request
}) => {
	const shelf = await makeCollection(request, uniqueName('Autographs'));
	const first = await makeItem(request, uniqueName('Signed photo'));
	const second = await makeItem(request, uniqueName('Signed card'));
	await makeItem(request, uniqueName('Unsigned print'));
	await addToCollection(request, shelf.id, [first.id, second.id]);
	const name = uniqueName('In Person Autographs');
	const created = await request.post('/api/v1/collections', {
		data: {
			name,
			definition: {
				v: 1,
				where: { op: 'and', children: [{ kind: 'collection', mode: 'any', in: [shelf.id] }] },
				sort: []
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const smart = (await created.json()) as { id: string };
	trackCollection(smart.id);

	await page.goto(`/collections/${smart.id}`);
	await page.getByRole('button', { name: 'Export' }).click();
	const dialog = page.getByRole('dialog', { name: 'Export this collection' });
	await expect(dialog.getByRole('button', { name: /Its conditions/ })).toBeDisabled();
	await expect(dialog).toContainText('a collection condition cannot be in a bundle');

	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/desktop-export-snapshot.png` });
	await page.setViewportSize({ width: 390, height: 800 });
	if (shots) await page.screenshot({ path: `${shots}/phone-export-snapshot.png` });
	await page.setViewportSize({ width: 1280, height: 720 });

	const download = page.waitForEvent('download');
	await dialog.getByRole('button', { name: /What it holds now/ }).click();
	await confirmExport(page);
	const file = JSON.parse(
		await (
			await (await download).createReadStream()
		)
			.toArray()
			.then((c) => Buffer.concat(c).toString())
	) as {
		collections: { name: string; definition: unknown; item_refs: string[] }[];
		items: { name: string }[];
	};

	expect(file.collections.map((c) => [c.name, c.definition])).toEqual([[name, null]]);
	expect(file.collections[0].item_refs.sort()).toEqual([first.id, second.id].sort());
	expect(file.items).toHaveLength(2);
});
