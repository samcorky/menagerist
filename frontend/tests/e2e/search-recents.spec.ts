import { test, expect, type Page } from './fixtures';
import { ownedData, removeExamplePacks, searchPopup, uniqueName } from './helpers';

/** The search popup remembers what was searched for and opened, and offers it again. */
const { makeItem, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	// The e2e account is shared: leave what it remembers as it was found.
	for (const list of ['palette.searches', 'palette.opened']) {
		const held = await request.post(`/api/v1/me/memory/${list}/sync`, { data: { entries: [] } });
		const entries = ((await held.json()) as { key: string }[]).map((e) => ({
			key: e.key,
			value: {},
			removed: true
		}));
		await request.post(`/api/v1/me/memory/${list}/sync`, { data: { entries } });
	}
	await cleanUp(request);
	await removeExamplePacks(request);
});

const input = (page: Page) => searchPopup(page).getByPlaceholder('Search everything…');

async function openPopup(page: Page) {
	await page.keyboard.press('/');
	await expect(searchPopup(page)).toBeVisible();
}

test('a search and the result opened from it come back when the popup opens empty', async ({
	page,
	request
}) => {
	const word = uniqueName('Recentword').replace(/[^a-z0-9]/gi, '');
	const item = await makeItem(request, `${word} Atlas`);

	await page.goto('/');
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await openPopup(page);
	await expect(searchPopup(page).getByText('Recent searches', { exact: true })).toHaveCount(0);

	await input(page).fill(word);
	await searchPopup(page)
		.getByRole('option', { name: new RegExp(`${word} Atlas`) })
		.click();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));
	await expect(page.getByText(`${word} Atlas`).first()).toBeVisible();

	await openPopup(page);
	const popup = searchPopup(page);
	await expect(popup.getByText('Recent searches', { exact: true })).toBeVisible();
	await expect(popup.getByRole('option', { name: word, exact: true })).toBeVisible();
	await expect(popup.getByText('Recently opened', { exact: true })).toBeVisible();
	await expect(popup.getByRole('option', { name: new RegExp(`${word} Atlas`) })).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/recents-desktop.png` });
		await page.keyboard.press('Escape');
		await page.setViewportSize({ width: 390, height: 800 });
		await page.getByRole('button', { name: 'Search', exact: true }).first().click();
		await expect(searchPopup(page).getByText('Recent searches', { exact: true })).toBeVisible();
		await page.waitForTimeout(600);
		await page.screenshot({ path: `${shots}/recents-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
		await page.keyboard.press('Escape');
		await openPopup(page);
	}

	// A recent search fills the field and runs again.
	await popup.getByRole('option', { name: word, exact: true }).click();
	await expect(input(page)).toHaveValue(word);
	await expect(popup.getByRole('option', { name: new RegExp(`${word} Atlas`) })).toBeVisible();
});

test('a recent result opens, and the lists can be cleared', async ({ page, request }) => {
	const word = uniqueName('Clearword').replace(/[^a-z0-9]/gi, '');
	const item = await makeItem(request, `${word} Globe`);

	await page.goto('/');
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await openPopup(page);
	await input(page).fill(word);
	await searchPopup(page)
		.getByRole('option', { name: new RegExp(`${word} Globe`) })
		.click();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));

	await page.goto('/');
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await openPopup(page);
	await searchPopup(page)
		.getByRole('option', { name: new RegExp(`${word} Globe`) })
		.click();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));
	await expect(page.getByText(`${word} Globe`).first()).toBeVisible();

	await openPopup(page);
	await searchPopup(page)
		.getByRole('option', { name: 'Clear recent searches and results' })
		.click();
	await expect(searchPopup(page).getByText('Recent searches', { exact: true })).toHaveCount(0);
	await expect(searchPopup(page).getByText('Recently opened', { exact: true })).toHaveCount(0);
	await expect(searchPopup(page).getByText(/Type to search/)).toBeVisible();
});

test('what was searched for follows the person to a device that has never seen it', async ({
	page,
	request
}) => {
	const word = uniqueName('Syncword').replace(/[^a-z0-9]/gi, '');
	const item = await makeItem(request, `${word} Compass`);

	await page.goto('/');
	await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
	await openPopup(page);
	await input(page).fill(word);
	await searchPopup(page)
		.getByRole('option', { name: new RegExp(`${word} Compass`) })
		.click();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));

	// It is kept on the server a moment after, not only in this browser.
	await expect
		.poll(async () => {
			const kept = await request.get('/api/v1/me/memory');
			const lists = ((await kept.json()) as { lists: Record<string, { key: string }[]> }).lists;
			return lists['palette.searches']?.map((e) => e.key);
		})
		.toContain(word.toLowerCase());

	// A device with nothing kept locally gets it from the server.
	await page.evaluate(() => localStorage.clear());
	await page.reload();
	await expect(page.getByText(`${word} Compass`).first()).toBeVisible();
	await openPopup(page);
	await expect(searchPopup(page).getByText('Recent searches', { exact: true })).toBeVisible();
	await expect(searchPopup(page).getByRole('option', { name: word, exact: true })).toBeVisible();
});
