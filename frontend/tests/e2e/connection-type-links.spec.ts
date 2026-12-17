import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** Each connection type links to its connections and to the items that use it (#1470, #536). */
const { makeItem, cleanUp } = ownedData();
const edgeTypeIds: string[] = [];
test.afterEach(async ({ request }) => {
	await cleanUp(request);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

test('a type says how many connections it has and opens them or their items', async ({
	page,
	request
}) => {
	const used = uniqueName('Signed by');
	const idle = uniqueName('Never used');
	const slugOf = (label: string) => label.toLowerCase().replace(/[^a-z0-9]+/g, '-');
	for (const label of [used, idle]) {
		const made = await request.post('/api/v1/edge-types', { data: { slug: slugOf(label), label } });
		expect(made.ok(), await made.text()).toBe(true);
		edgeTypeIds.push(((await made.json()) as { id: string }).id);
	}
	const book = await makeItem(request, uniqueName('Signed book'));
	const person = await makeItem(request, uniqueName('Signer'));
	const joined = await request.post('/api/v1/edges', {
		data: { source_id: book.id, target_id: person.id, type: slugOf(used) }
	});
	expect(joined.ok(), await joined.text()).toBe(true);

	await page.goto('/library/connection-types');
	const idleRow = page.getByRole('listitem').filter({ hasText: idle });
	await expect(idleRow.getByText('Not used yet')).toBeVisible();
	await expect(idleRow.getByRole('link', { name: 'Show items' })).toHaveCount(0);

	const row = page.getByRole('listitem').filter({ hasText: used });
	await row.getByRole('link', { name: 'Show 1 connection' }).click();
	await expect(page.getByRole('row').filter({ hasText: book.name })).toHaveCount(1);

	await page.goBack();
	await row.getByRole('link', { name: 'Show items' }).click();
	// The items that have one are listed, and the filter is an ordinary one to edit.
	await expect(page.getByText(book.name).first()).toBeVisible();
	await expect(page.getByText(person.name).first()).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.goBack();
		await expect(row.getByRole('link', { name: 'Show items' })).toBeVisible();
		await page.screenshot({ path: `${shots}/connection-type-links-desktop.png` });
		await page.setViewportSize({ width: 390, height: 780 });
		await page.screenshot({ path: `${shots}/connection-type-links-phone.png` });
	}
});
