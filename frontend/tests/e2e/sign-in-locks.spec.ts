import { expect, request, apiSessionOptions, test, type Page } from './fixtures';
import { createUserViaApi, type E2EUser } from './helpers';

/** The Users page's Locked filter, the summary of locks that belong to no account, and its links. */

const userRow = (page: Page, user: E2EUser) =>
	page.getByRole('table', { name: 'Users' }).getByRole('row').filter({ hasText: user.username });

const ENDS = '2026-12-30T14:05:00Z';

// Locking a real address on the shared test server would lock out the other tests, so the summary
// of address, name and browser locks is answered here; the accounts come from the server.
async function stubLocks(page: Page, accounts: number) {
	await page.route('**/api/v1/users/locks', (route) =>
		route.fulfill({
			json: {
				accounts: { count: accounts, first_ends_at: ENDS, last_ends_at: ENDS },
				unknown_names: { count: 2, first_ends_at: ENDS, last_ends_at: '2026-12-30T14:20:00Z' },
				addresses: { count: 1, first_ends_at: ENDS, last_ends_at: ENDS },
				browsers: { count: 0, first_ends_at: null, last_ends_at: null }
			}
		})
	);
}

test('the Locked filter shows only locked accounts and is kept in the address', async ({
	page,
	playwright,
	workerBaseURL,
	workerSession
}) => {
	const adminApi = await request.newContext(apiSessionOptions(workerBaseURL, workerSession));
	const locked = await createUserViaApi(adminApi, workerBaseURL, { prefix: 'lockedf' });
	const open = await createUserViaApi(adminApi, workerBaseURL, { prefix: 'openf' });
	await adminApi.dispose();

	const anonymous = await playwright.request.newContext({ baseURL: workerBaseURL });
	for (let attempt = 0; attempt < 5; attempt++) {
		await anonymous.post('/api/v1/auth/login', {
			data: { username: locked.username, password: 'definitely-not-it-1' }
		});
	}
	await anonymous.dispose();

	await page.goto('/admin/users');
	await expect(userRow(page, open)).toBeVisible();
	const filter = page.getByRole('button', { name: /^Locked/ });
	await filter.click();

	await expect(page).toHaveURL(/\/admin\/users\?locked=true$/);
	await expect(filter).toHaveAttribute('aria-pressed', 'true');
	await expect(userRow(page, locked)).toBeVisible();
	await expect(userRow(page, open)).toHaveCount(0);

	await userRow(page, locked).getByRole('button', { name: 'Unlock' }).click();
	await expect(page.getByText('Account unlocked')).toBeVisible();
	await expect(userRow(page, locked)).toHaveCount(0);

	await page.goBack();
	await expect(page).toHaveURL(/\/admin\/users$/);
	await expect(userRow(page, open)).toBeVisible();
});

test('locks that belong to no account are summarised, with a way to Status', async ({ page }) => {
	await stubLocks(page, 1);
	await page.goto('/admin/users#sign-in-protection');

	const summary = page.locator('#sign-in-protection');
	await expect(summary.getByText('Sign-in protection')).toBeVisible();
	await expect(summary.getByText('2 sign-in names matching no account')).toBeVisible();
	await expect(summary.getByText('1 client address')).toBeVisible();
	await expect(summary.getByText(/remembered browser/)).toHaveCount(0);
	await expect(summary.getByText(/^Ends between /)).toBeVisible();
	await expect(summary.getByText(/proxy's\s+address/)).toBeVisible();
	await expect(page.getByRole('button', { name: /^Locked/ })).toContainText('1');

	for (const width of [1280, 390]) {
		await page.setViewportSize({ width, height: 900 });
		const overflow = await page.evaluate(
			() => document.documentElement.scrollWidth - document.documentElement.clientWidth
		);
		expect(overflow, `width ${width}`).toBeLessThanOrEqual(0);
		if (process.env.SHOTS_DIR) {
			await page.screenshot({ path: `${process.env.SHOTS_DIR}/sign-in-locks-${width}.png` });
		}
	}

	await summary.getByRole('link', { name: 'Open Status' }).click();
	await expect(page).toHaveURL(/\/status$/);
});
