import { expect, test, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Which way a page change moves (design §22): switching between two destinations the navigation
 * lists only fades, and going into an item slides in as a step. The page sets
 * `data-nav-direction` on the root while it transitions, so this records what it set.
 */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

async function watchDirections(page: Page) {
	await page.evaluate(() => {
		const seen: string[] = [];
		(window as unknown as { __directions: string[] }).__directions = seen;
		new MutationObserver(() => {
			const value = document.documentElement.dataset.navDirection;
			if (value && seen[seen.length - 1] !== value) seen.push(value);
		}).observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['data-nav-direction']
		});
	});
}

const directions = (page: Page) =>
	page.evaluate(() => (window as unknown as { __directions: string[] }).__directions);

test('switching between two sidebar destinations fades; opening an item slides in', async ({
	page,
	request
}) => {
	test.skip(!!test.info().project.name.match(/mobile/i), 'the sidebar is a drawer on a phone');
	const item = await makeItem(request, uniqueName('Peer test'));
	await page.goto('/library/item-types');
	await watchDirections(page);

	await page.getByRole('link', { name: 'Saved fields' }).click();
	await expect(page).toHaveURL(/\/library\/saved-fields/);
	await expect.poll(() => directions(page)).toEqual(['fade']);

	await page.goto(`/items?q=${encodeURIComponent(item.name)}`);
	await watchDirections(page);
	await page.getByRole('link', { name: item.name }).first().click();
	await expect(page).toHaveURL(new RegExp(`/items/${item.id}`));
	await expect.poll(() => directions(page)).toEqual(['forward']);
});

test('a navigation destination fades in from a page the navigation does not list', async ({
	page,
	request
}) => {
	test.skip(!!test.info().project.name.match(/mobile/i), 'the sidebar is a drawer on a phone');
	const item = await makeItem(request, uniqueName('Peer test'));
	await page.goto(`/items/${item.id}`);
	await expect(page.getByText(item.name).first()).toBeVisible();
	await watchDirections(page);

	await page.getByRole('link', { name: 'Saved fields' }).click();
	await expect(page).toHaveURL(/\/library\/saved-fields/);
	await expect.poll(() => directions(page)).toEqual(['fade']);
});

test('Back on an item opened from a link slides back to Items', async ({ page, request }) => {
	const item = await makeItem(request, uniqueName('Peer test'));
	await page.goto(`/items/${item.id}`);
	await expect(page.getByText(item.name).first()).toBeVisible();
	await watchDirections(page);

	await page.getByRole('button', { name: 'Back', exact: true }).click();
	await expect(page).toHaveURL(/\/items$/);
	await expect.poll(() => directions(page)).toEqual(['back']);
});

test('a Back the browser has already animated is not animated again', async ({ page }) => {
	// No test browser can swipe, so it is told what a swipe would report.
	await page.addInitScript(() =>
		Object.defineProperty(PopStateEvent.prototype, 'hasUAVisualTransition', { get: () => true })
	);
	await page.goto('/library/item-types');
	await watchDirections(page);
	await page.getByRole('link', { name: 'Saved fields' }).click();
	await expect.poll(() => directions(page)).toEqual(['fade']);

	await page.goBack();
	await expect(page).toHaveURL(/\/library\/item-types/);
	await page.waitForTimeout(500);
	expect(await directions(page)).toEqual(['fade']);
});
