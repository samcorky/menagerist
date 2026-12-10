import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** The shared search box: its own Clear button, and not the browser's. */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

test('the search box clears from its Clear button and keeps focus', async ({ page, request }) => {
	test.setTimeout(120_000);
	const prefix = uniqueName('Clear').replace(/\W+/g, '');
	await makeItem(request, `${prefix} One`);
	await page.goto('/items');
	const box = page.getByPlaceholder('Search your items…');
	const clear = page.getByRole('button', { name: 'Clear search' });

	await expect(clear).toHaveCount(0);
	await box.fill(prefix);
	await expect(page).toHaveURL(new RegExp(`q=${prefix}`));
	await clear.click();

	await expect(box).toHaveValue('');
	await expect(box).toBeFocused();
	await expect(clear).toHaveCount(0);
	await expect(page).not.toHaveURL(/q=/);
});
