import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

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
