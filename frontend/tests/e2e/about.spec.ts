import { expect, test, type Page } from './fixtures';

/**
 * The About page: which version this is, and the credit each outside source asks for. A source
 * that is off is not used, so it is not credited.
 *
 * The page reads the sources once when it opens, and the server may serve a setting from its
 * short cache for a few seconds after another process changed it, so each check opens the page
 * again until it shows what was set, rather than waiting on a page that has already loaded.
 */
const TMDB_ENABLED = 'enrichment_tmdb.enabled';
const OPEN_LIBRARY_ENABLED = 'enrichment_open_library.enabled';

test.afterEach(async ({ request }) => {
	await request.delete(`/api/v1/settings/instance/${TMDB_ENABLED}`);
	await request.delete(`/api/v1/settings/instance/${OPEN_LIBRARY_ENABLED}`);
});

async function openAbout(page: Page, check: () => Promise<void>) {
	await expect(async () => {
		await page.goto('/settings/about');
		await expect(page.getByTestId('about-app')).toBeVisible({ timeout: 3000 });
		await check();
	}).toPass({ timeout: 20_000 });
}

test('About shows the version and no credits while no source asks for one', async ({ page }) => {
	await openAbout(page, async () => {
		await expect(page.getByRole('heading', { name: 'About', level: 1 })).toBeVisible();
		await expect(page.getByTestId('about-app')).toContainText(/^This install\s*Menagerist v\d/);
		await expect(page.getByTestId('about-credits')).toHaveCount(0);
	});
});

test('an administrator also sees the build', async ({ page }) => {
	await openAbout(page, async () => {
		const build = page.getByTestId('about-build');
		await expect(build).toContainText('Migration', { timeout: 3000 });
		await expect(build).not.toContainText('Application');
	});
});

test('TMDB and Open Library are credited while they are turned on, and not once off', async ({
	page,
	request
}) => {
	const on = await request.patch('/api/v1/settings/instance', {
		data: { values: { [TMDB_ENABLED]: true, [OPEN_LIBRARY_ENABLED]: true } }
	});
	expect(on.ok(), await on.text()).toBe(true);

	await openAbout(page, async () => {
		const credits = page.getByTestId('about-credits');
		await expect(credits).toContainText('not endorsed, certified, or otherwise approved by TMDB', {
			timeout: 3000
		});
		await expect(credits.getByRole('img', { name: 'TMDB logo' })).toBeVisible();
		await expect(credits).toContainText('Open Library', { timeout: 3000 });
		await expect(credits.getByRole('img', { name: 'Open Library logo' })).toBeVisible();
		await expect(credits.getByRole('link', { name: /TMDB/ })).toHaveAttribute(
			'href',
			'https://www.themoviedb.org'
		);
	});

	await request.delete(`/api/v1/settings/instance/${TMDB_ENABLED}`);
	await request.delete(`/api/v1/settings/instance/${OPEN_LIBRARY_ENABLED}`);
	await openAbout(page, async () => {
		await expect(page.getByTestId('about-credits')).toHaveCount(0, { timeout: 3000 });
	});
});

test('a source that is turned off is still credited while pictures kept from it exist', async ({
	page
}) => {
	// A kept picture needs a real source to fetch it from, so the server's answer is stood in for.
	await page.route('**/api/v1/enrichment/credits', (route) =>
		route.fulfill({
			json: [
				{
					key: 'tmdb',
					label: 'TMDB',
					attribution: 'This application uses TMDB and the TMDB APIs but is not endorsed by TMDB.',
					website: 'https://www.themoviedb.org',
					turned_off: true
				}
			]
		})
	);

	await openAbout(page, async () => {
		const credits = page.getByTestId('about-credits');
		await expect(credits).toContainText('This application uses TMDB', { timeout: 3000 });
		await expect(credits.getByRole('img', { name: 'TMDB logo' })).toBeVisible();
		await expect(credits.getByTestId('credit-turned-off')).toContainText(
			'pictures kept from it are still here'
		);
	});
});

test('About is reached from the settings page', async ({ page }) => {
	await page.goto('/settings');

	await page.getByRole('link', { name: /About/ }).first().click();

	await expect(page).toHaveURL(/\/settings\/about$/);
});

test('DigiKey is credited with its logo', async ({ page }) => {
	await page.route('**/api/v1/enrichment/credits', (route) =>
		route.fulfill({
			json: [
				{
					key: 'digikey',
					label: 'DigiKey',
					attribution: 'Data from DigiKey.',
					website: 'https://www.digikey.com',
					turned_off: false
				}
			]
		})
	);

	for (const [width, height] of [
		[1000, 700],
		[390, 760]
	]) {
		await page.setViewportSize({ width, height });
		await openAbout(page, async () => {
			const credits = page.getByTestId('about-credits');
			await expect(credits).toContainText('Data from DigiKey.', { timeout: 3000 });
			await expect(credits.getByRole('img', { name: 'DigiKey logo' })).toBeVisible();
		});
		if (process.env.SHOTS_DIR) {
			await page
				.getByTestId('about-credits')
				.screenshot({ path: `${process.env.SHOTS_DIR}/digikey-credit-${width}.png` });
		}
	}
});
