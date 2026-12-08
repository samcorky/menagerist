import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The full Lucide set is a separate, lazy chunk. A person whose types use an icon outside the
 * curated set gets it fetched while idle at start (so those icons are drawn at once); everyone
 * else never fetches it unless they open the icon picker (#885).
 */
const { makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

// The built chunks have hashed names, so the full set is recognised by what it holds: a
// script far larger than the curated icons, naming an icon outside them.
const watchChunk = (page: Page) => {
	const requested: string[] = [];
	page.on('response', async (response) => {
		if (!response.url().endsWith('.js')) return;
		const body = await response.text().catch(() => '');
		if (body.length > 300_000 && body.includes('wine-off')) requested.push(response.url());
	});
	return requested;
};

test('a person who has needed the full set gets it fetched at the next start', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Wine'));
	await request.patch(`/api/v1/node-types/${type.id}`, { data: { icon: 'wine-off' } });
	// The first page that draws the icon fetches the set, and remembers that it was needed.
	await page.goto('/library/item-types');
	await expect(page.getByText(type.label).first()).toBeVisible();
	await expect
		.poll(() => page.evaluate(() => localStorage.getItem('menagerist.needs-all-icons')))
		.toBe('1');

	// A fresh start on a page that shows no such icon fetches it anyway, while idle.
	const requested = watchChunk(page);
	await page.goto('/settings');
	await expect.poll(() => requested.length).toBeGreaterThan(0);
});

test('a person who has never needed it does not fetch it at start', async ({ page }) => {
	await page.goto('/settings');
	await page.evaluate(() => localStorage.removeItem('menagerist.needs-all-icons'));
	const requested = watchChunk(page);

	await page.reload();
	await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeVisible();
	// Give an idle callback every chance to run, then check nothing was asked for.
	await page.waitForTimeout(3000);
	expect(requested).toEqual([]);
});
