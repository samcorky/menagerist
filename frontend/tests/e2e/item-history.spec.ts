import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';
import { itemWithPhoto, photo } from './photo-helpers';

/** An item's History card: closed until asked, then newest first (#1068). */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('the history says what changed, once opened', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('History'));
	const renamed = `${item.name} renamed`;
	await request.patch(`/api/v1/nodes/${item.id}`, { data: { name: renamed } });
	let reads = 0;
	page.on('request', (r) => {
		if (r.url().includes(`/nodes/${item.id}/history`)) reads++;
	});

	await page.goto(`/items/${item.id}`);
	const card = page.getByTestId('item-history');
	await expect(card).toBeVisible();
	// Nothing is read until it is opened.
	expect(reads).toBe(0);
	await card.getByRole('button', { name: 'Show' }).click();

	await expect(card.getByRole('listitem')).toHaveCount(2);
	const newest = card.getByRole('listitem').first();
	await expect(newest).toContainText('Changed');
	await expect(newest).toContainText('You');
	await expect(newest).toContainText(item.name);
	await expect(newest).toContainText(renamed);
	await expect(card.getByRole('listitem').last()).toContainText('Created');
});

test('a bulk change is marked as one, and does not count as your own edit', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('History bulk'));
	const before = (await (await request.get(`/api/v1/nodes/${item.id}`)).json()) as {
		edited_at: string;
	};
	const tagged = await request.post('/api/v1/nodes/tags', {
		data: { ids: [item.id], add: ['bulk'] }
	});
	expect(tagged.ok(), await tagged.text()).toBeTruthy();

	// The tag landed, and the time of the person's own last edit stayed where it was.
	const after = (await (await request.get(`/api/v1/nodes/${item.id}`)).json()) as {
		tags: string[];
		edited_at: string;
		updated_at: string;
	};
	expect(after.tags).toContain('bulk');
	expect(after.edited_at).toBe(before.edited_at);
	expect(after.updated_at).not.toBe(before.edited_at);

	await page.goto(`/items/${item.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();
	await expect(card.getByRole('listitem').first()).toContainText('You, in a bulk action');
});

test('a photo added, made the cover and renamed shows in the history', async ({
	page,
	request
}) => {
	const { item, assetId } = await itemWithPhoto(request, makeItem, uniqueName('History photo'));
	const renamed = await request.patch(`/api/v1/media/${assetId}`, {
		data: { filename: 'renamed.png' }
	});
	expect(renamed.ok(), await renamed.text()).toBeTruthy();

	await page.goto(`/items/${item.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();

	const entries = card.getByRole('listitem');
	await expect(entries).toHaveCount(4);
	await expect(entries.nth(0)).toContainText('File renamed: big.png to renamed.png');
	await expect(entries.nth(1)).toContainText('Made the cover');
	await expect(entries.nth(2)).toContainText('Photo added: big.png');
	await expect(entries.nth(3)).toContainText('Created');

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/desktop-history-photo.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/phone-history-photo.png` });
	}
});

test('a change can be undone from the history, and what changed since is left', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('History undo'));
	const renamed = `${item.name} renamed`;
	await request.patch(`/api/v1/nodes/${item.id}`, {
		data: { name: renamed, description: 'A first description' }
	});
	await request.patch(`/api/v1/nodes/${item.id}`, { data: { description: 'Rewritten later' } });

	await page.goto(`/items/${item.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();
	const entries = card.getByRole('listitem');
	await expect(entries).toHaveCount(3);

	// The older change: the name is put back, the description has moved on.
	const older = entries.nth(1);
	await older.getByRole('button', { name: 'Undo this change' }).click();
	const shots = process.env.SHOTS_DIR;
	if (shots) await card.screenshot({ path: `${shots}/desktop-history-undo.png` });
	await older.getByRole('button', { name: 'Undo', exact: true }).click();

	await expect(page.getByText('Put back: Name')).toBeVisible();
	await expect(page.getByText('Description changed again since')).toBeVisible();
	await expect(entries).toHaveCount(4);
	await expect(entries.first()).toContainText('Put an earlier change back');
	await expect(entries.first()).toContainText(renamed);
	// Its original no longer offers an undo; the change that is still standing does.
	await expect(entries.nth(2).getByRole('button', { name: 'Undo this change' })).toHaveCount(0);
	await expect(entries.nth(1).getByRole('button', { name: 'Undo this change' })).toBeVisible();
	const stored = (await (await request.get(`/api/v1/nodes/${item.id}`)).json()) as {
		name: string;
		description: string;
	};
	expect(stored).toMatchObject({ name: item.name, description: 'Rewritten later' });

	if (shots) {
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/phone-history-undo.png` });
	}
});

test('a bulk action can be undone from any item it touched', async ({ page, request }) => {
	const first = await makeItem(request, uniqueName('Bulk undo'));
	const second = await makeItem(request, uniqueName('Bulk undo'));
	const tagged = await request.post('/api/v1/nodes/tags', {
		data: { ids: [first.id, second.id], add: ['bulk'] }
	});
	expect(tagged.ok(), await tagged.text()).toBeTruthy();

	await page.goto(`/items/${first.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();
	const newest = card.getByRole('listitem').first();
	await expect(newest).toContainText('You, in a bulk action');
	await newest.getByRole('button', { name: 'Undo everything changed together' }).click();
	const shots = process.env.SHOTS_DIR;
	if (shots) await card.screenshot({ path: `${shots}/desktop-history-undo-run.png` });
	await newest.getByRole('button', { name: 'Undo all' }).click();

	await expect(page.getByText('Put back 2 items')).toBeVisible();
	for (const item of [first, second]) {
		const stored = (await (await request.get(`/api/v1/nodes/${item.id}`)).json()) as {
			tags: string[];
		};
		expect(stored.tags).toEqual([]);
	}
	await expect(card.getByRole('listitem').first()).toContainText('Put an earlier change back');
	if (shots) {
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/phone-history-undo-run.png` });
	}
});

test('a connection added by mistake can be taken away from the history', async ({
	page,
	request
}) => {
	const first = await makeItem(request, uniqueName('Connect undo'));
	const second = await makeItem(request, uniqueName('Connect undo'));
	const made = await request.post('/api/v1/edges', {
		data: { source_id: first.id, target_id: second.id, type: 'owns' }
	});
	expect(made.ok(), await made.text()).toBeTruthy();
	const edge = (await made.json()) as { id: string };

	await page.goto(`/items/${first.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();
	const newest = card.getByRole('listitem').first();
	await newest.getByRole('button', { name: 'Undo this change' }).click();
	const shots = process.env.SHOTS_DIR;
	if (shots) await card.screenshot({ path: `${shots}/desktop-history-undo-connection.png` });
	await newest.getByRole('button', { name: 'Undo', exact: true }).click();

	await expect(page.getByText('Connection taken away')).toBeVisible();
	const gone = await request.get(`/api/v1/edges/${edge.id}`);
	expect(gone.status()).toBe(404);
	await expect(card.getByRole('listitem').first()).toContainText('Put an earlier change back');
	if (shots) {
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/phone-history-undo-connection.png` });
	}
});

test('a photo taken off an item can be put back from the history', async ({ page, request }) => {
	const { item, assetId } = await itemWithPhoto(request, makeItem, uniqueName('Photo undo'));
	const detached = await request.delete(
		`/api/v1/media/${assetId}/attachments?target_type=node&target_id=${item.id}&attribute_key=cover`
	);
	expect(detached.ok(), await detached.text()).toBeTruthy();

	await page.goto(`/items/${item.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();
	const newest = card.getByRole('listitem').first();
	await expect(newest).toContainText('Photo removed: big.png');
	await newest.getByRole('button', { name: 'Undo this change' }).click();
	const shots = process.env.SHOTS_DIR;
	if (shots) await card.screenshot({ path: `${shots}/desktop-history-undo-photo.png` });
	await newest.getByRole('button', { name: 'Undo', exact: true }).click();

	await expect(page.getByText('File put back on the item')).toBeVisible();
	const held = await request.get(`/api/v1/nodes/${item.id}/media`);
	expect(held.ok(), await held.text()).toBeTruthy();
	expect(JSON.stringify(await held.json())).toContain(assetId);
	await expect(card.getByRole('listitem').first()).toContainText('Put an earlier change back');
	if (shots) {
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await card.screenshot({ path: `${shots}/phone-history-undo-photo.png` });
	}
});

test('a photo taken off a connection can be put back from the history', async ({
	page,
	request
}) => {
	const first = await makeItem(request, uniqueName('Edge photo'));
	const second = await makeItem(request, uniqueName('Edge photo'));
	const made = await request.post('/api/v1/edges', {
		data: { source_id: first.id, target_id: second.id, type: 'owns' }
	});
	expect(made.ok(), await made.text()).toBeTruthy();
	const edge = (await made.json()) as { id: string };
	const attached = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: { name: 'big.png', mimeType: 'image/png', buffer: photo(1500, 1000) },
			target_type: 'edge',
			target_id: edge.id
		}
	});
	expect(attached.ok(), await attached.text()).toBeTruthy();
	const assetId = ((await attached.json()) as { asset_id: string }).asset_id;
	const detached = await request.delete(
		`/api/v1/media/${assetId}/attachments?target_type=edge&target_id=${edge.id}`
	);
	expect(detached.ok(), await detached.text()).toBeTruthy();

	await page.goto(`/items/${first.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();
	const newest = card.getByRole('listitem').first();
	await expect(newest).toContainText('Photo removed: big.png');
	await newest.getByRole('button', { name: 'Undo this change' }).click();
	await newest.getByRole('button', { name: 'Undo', exact: true }).click();

	await expect(page.getByText('File put back on the item')).toBeVisible();
	const held = await request.get(`/api/v1/edges/${edge.id}/media`);
	expect(held.ok(), await held.text()).toBeTruthy();
	expect(JSON.stringify(await held.json())).toContain(assetId);
});

test('a review applied by hand offers one undo for all of it only when it made several', async ({
	page,
	request
}) => {
	const item = await makeItem(request, uniqueName('History group'));
	const entry = (id: string, group: string, name: string) => ({
		id,
		item_ids: [item.id],
		actor_id: '00000000-0000-7000-8000-000000000002',
		via_token: false,
		run_id: null,
		undoes: null,
		group_id: group,
		cause: 'enrichment',
		subject_kind: 'item',
		subject_id: item.id,
		action: 'updated',
		changes: { name: { old: 'Before', new: name } },
		created_at: '2026-12-24T09:00:00Z'
	});
	await page.route(`**/nodes/${item.id}/history*`, (route) =>
		route.fulfill({
			json: [entry('c', 'lone', 'Alone'), entry('b', 'pair', 'Second'), entry('a', 'pair', 'First')]
		})
	);

	await page.goto(`/items/${item.id}`);
	const card = page.getByTestId('item-history');
	await card.getByRole('button', { name: 'Show' }).click();

	const items = card.getByRole('listitem');
	await expect(items).toHaveCount(3);
	const together = { name: 'Undo everything changed together' };
	await expect(items.nth(0).getByRole('button', { name: 'Undo this change' })).toBeVisible();
	await expect(items.nth(0).getByRole('button', together)).toHaveCount(0);
	await expect(items.nth(1).getByRole('button', together)).toBeVisible();
	await expect(items.nth(2).getByRole('button', together)).toBeVisible();
});
