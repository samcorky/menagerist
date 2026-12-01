import { expect, test } from './fixtures';

/**
 * The About page: which version this is, and the credit each outside source asks for. A source
 * that is off is not used, so it is not credited.
 */
const TMDB_ENABLED = 'enrichment_tmdb.enabled';

test.afterEach(async ({ request }) => {
	await request.delete(`/api/v1/settings/instance/${TMDB_ENABLED}`);
});

test('About shows the version and no credits while no source asks for one', async ({ page }) => {
	await page.goto('/settings/about');

	await expect(page.getByRole('heading', { name: 'About', level: 1 })).toBeVisible();
	await expect(page.getByTestId('about-app')).toContainText(/^This install\s*Menagerist v\d/);
	await expect(page.getByTestId('about-credits')).toHaveCount(0);
});

test('TMDB is credited while it is turned on, and not once it is off', async ({
	page,
	request
}) => {
	const on = await request.patch('/api/v1/settings/instance', {
		data: { values: { [TMDB_ENABLED]: true } }
	});
	expect(on.ok(), await on.text()).toBe(true);

	await page.goto('/settings/about');
	const credits = page.getByTestId('about-credits');
	await expect(credits).toContainText('TMDB');
	await expect(credits).toContainText('not endorsed, certified, or otherwise approved by TMDB');
	await expect(credits.getByRole('img', { name: 'TMDB logo' })).toBeVisible();

	await request.delete(`/api/v1/settings/instance/${TMDB_ENABLED}`);
	await page.reload();
	await expect(page.getByTestId('about-app')).toBeVisible();
	await expect(page.getByTestId('about-credits')).toHaveCount(0);
});

test('About is reached from the settings page', async ({ page }) => {
	await page.goto('/settings');

	await page.getByRole('link', { name: /About/ }).first().click();

	await expect(page).toHaveURL(/\/settings\/about$/);
});
