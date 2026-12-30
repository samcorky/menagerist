import { expect, request, test, type Page } from '@playwright/test';
import { apiSessionOptions, signInViaApi } from './fixtures';
import { createUserViaApi, type E2EUser, skipDeviceNamePrompt } from './helpers';

/**
 * Runs in the `auth` project against its own backend and an empty database (menagerist_auth),
 * so the first-run setup is real. The tests build on each other, so the file is serial.
 *
 * The database is recreated empty by `poe e2e-migrate` (part of `poe test-e2e`). Running the
 * file twice without migrating in between skips it, with a note saying so.
 */
test.describe.configure({ mode: 'serial' });

const ADMIN = { name: 'Auth Admin', username: 'auth-admin', password: 'auth-admin-pass-1' };

let baseURL = '';
let member: E2EUser;
let newcomer: E2EUser;

const accountMenu = (page: Page, name: string) =>
	page.getByRole('button', { name: `Account menu for ${name}` });

async function signInThroughForm(page: Page, username: string, password: string) {
	await page.getByLabel('Username').fill(username);
	await page.getByLabel('Password', { exact: true }).fill(password);
	await skipDeviceNamePrompt(page);
	await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

/** The page goes to /login at once; the server's answer follows, so wait for it too. */
async function clickSignOut(page: Page) {
	const answered = page.waitForResponse((r) => r.url().endsWith('/api/v1/auth/logout'));
	await page.getByRole('menuitem', { name: 'Sign out' }).click();
	await expect(page).toHaveURL(/\/login/);
	expect((await answered).status()).toBe(204);
}

async function signOut(page: Page, name: string) {
	await accountMenu(page, name).click();
	await clickSignOut(page);
}

/** Opens /login and, if a session from an earlier test is still active, signs out of it. */
async function startSignedOut(page: Page) {
	await page.goto('/login');
	const menu = page.getByRole('button', { name: /^Account menu for / });
	await expect(menu.or(page.getByLabel('Username'))).toBeVisible();
	if (await menu.isVisible()) {
		await menu.click();
		await clickSignOut(page);
	}
}

async function adminApi() {
	const session = await signInViaApi(baseURL, ADMIN.username, ADMIN.password);
	return request.newContext(apiSessionOptions(baseURL, session));
}

test.beforeAll(async ({ playwright }, testInfo) => {
	baseURL = String(testInfo.project.use.baseURL);
	const api = await playwright.request.newContext({ baseURL });
	const res = await api.get('/api/v1/auth/status');
	const { setup_required } = (await res.json()) as { setup_required: boolean };
	await api.dispose();
	test.skip(
		!setup_required,
		'The auth database already has users. Run "E2E_WORKERS=1 uv run poe e2e-migrate" to recreate it empty.'
	);
});

// Changes nothing, so it can run before the setup that the later tests build on. Setup is a
// one-off, which is why a phone check of it has to live in this file.
test('the setup page and its restore view fit a phone without zooming', async ({ page }) => {
	for (const size of [
		{ width: 360, height: 740 },
		{ width: 320, height: 640 }
	]) {
		await page.setViewportSize(size);
		await page.goto('/setup');
		await expect(page.getByRole('heading', { name: 'Welcome to Menagerist' })).toBeVisible();
		await page.waitForLoadState('networkidle');
		await expectFitsAndReadable(page, size.width, 'setup');

		await page.getByRole('button', { name: 'Restore from backup instead' }).click();
		await expect(page.getByRole('heading', { name: 'Restore from backup' })).toBeVisible();
		await expectFitsAndReadable(page, size.width, 'restore');
	}
});

// The restore request stays open until it finishes, so the page watches the progress route.
// Both routes are answered here, which also keeps this test from changing the database.
test('a restore shows its phases while the backup is restored', async ({ page }) => {
	const phases = [
		{
			key: 'verify',
			label: 'Checking the backup',
			state: 'done',
			done: 9,
			total: 9,
			unit: 'bytes'
		},
		{
			key: 'database',
			label: 'Restoring your collection',
			state: 'done',
			done: 4210,
			total: 4210,
			unit: 'count'
		},
		{
			key: 'media',
			label: 'Restoring photos and files',
			state: 'running',
			done: 1240,
			total: 2000,
			unit: 'count'
		}
	];
	let finish!: () => void;
	const held = new Promise<void>((resolve) => (finish = resolve));
	await page.route('**/api/v1/backups/restore', async (route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		await held;
		await route.fulfill({ status: 400, json: { detail: 'unverified' } });
	});
	await page.route('**/api/v1/backups/restore/progress', (route) =>
		route.fulfill({ json: { phases, message: null, percent: 81, outcome: 'running' } })
	);

	await page.goto('/setup');
	await page.getByRole('button', { name: 'Restore from backup instead' }).click();
	await page.getByLabel('Backup file').setInputFiles({
		name: 'backup.tar.gz',
		mimeType: 'application/gzip',
		buffer: Buffer.from('backup')
	});
	await page.getByRole('button', { name: 'Restore backup', exact: true }).click();

	const bar = page.getByRole('progressbar', { name: 'Restore progress' });
	await expect(bar).toHaveAttribute('aria-valuenow', '81');
	await expect(page.getByText('81%')).toBeVisible();
	const steps = page.getByRole('list', { name: 'Steps' });
	await expect(steps.getByRole('listitem')).toHaveCount(3);
	await expect(steps.getByRole('listitem').nth(0)).toContainText('Checking the backup');
	await expect(steps.getByRole('listitem').nth(0)).toContainText('Done');
	await expect(steps.getByRole('listitem').nth(2)).toContainText('(1,240 of 2,000)');
	await expect(steps.getByRole('listitem').nth(2)).toContainText('In progress');
	await expect(page.getByText('Restoring photos and files').first()).toBeVisible();

	finish();
	await expect(
		page.getByText('This backup could not be verified.', { exact: false })
	).toBeVisible();
	await expect(bar).toHaveCount(0);
});

/** No sideways scroll, and no text field under 16px (iOS Safari zooms in on those). */
async function expectFitsAndReadable(page: Page, width: number, view: string) {
	const m = await page.evaluate(() => ({
		inner: window.innerWidth,
		scroll: document.documentElement.scrollWidth,
		small: [...document.querySelectorAll<HTMLInputElement>('input, textarea, select')]
			.filter(
				(el) =>
					!['checkbox', 'radio', 'hidden', 'file'].includes(el.type) &&
					el.getClientRects().length > 0 &&
					parseFloat(getComputedStyle(el).fontSize) < 16
			)
			.map((el) => `${el.tagName.toLowerCase()}[${el.type}] ${el.name || el.id}`)
	}));
	expect(m.inner, `${view} at ${width}: page zoomed out to fit`).toBeLessThanOrEqual(width);
	expect(m.scroll, `${view} at ${width}: page scrolls sideways`).toBeLessThanOrEqual(width);
	expect(m.small, `${view} at ${width}: controls under 16px`).toEqual([]);
}

test('first visit goes to setup, creates the administrator and signs them in', async ({ page }) => {
	await page.goto('/items');
	await expect(page).toHaveURL(/\/setup$/);
	await expect(page.getByRole('heading', { name: 'Welcome to Menagerist' })).toBeVisible();
	await page.getByRole('button', { name: 'Restore from backup instead' }).click();
	await expect(page.getByRole('heading', { name: 'Restore from backup' })).toBeVisible();
	await page.getByLabel('Backup file').setInputFiles({
		name: 'damaged.tar.gz',
		mimeType: 'application/gzip',
		buffer: Buffer.from('damaged backup')
	});
	await page.getByRole('button', { name: 'Restore backup', exact: true }).click();
	await expect(
		page.getByText('This backup could not be verified.', { exact: false })
	).toBeVisible();
	// Focus returns to the drop zone, the control a keyboard user operates; the file input
	// inside it is a hidden overlay.
	await expect(
		page.locator('div[role="button"]').filter({ has: page.locator('#setup-backup') })
	).toBeFocused();
	await page.getByRole('button', { name: 'Create an account instead' }).click();

	await page.getByLabel('Your name').fill(ADMIN.name);
	await page.getByLabel('Username').fill(ADMIN.username);
	await page.getByLabel('Password', { exact: true }).fill(ADMIN.password);
	await page.getByLabel('Confirm password').fill('something else entirely');
	await expect(page.getByText('The passwords do not match.')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Create account' })).toBeDisabled();
	await page.getByLabel('Confirm password').fill(ADMIN.password);
	await page.getByRole('button', { name: 'Create account' }).click();

	// A database with existing data shows what was claimed first; an empty one goes straight in.
	const carryOn = page.getByRole('button', { name: 'Continue' });
	const menu = accountMenu(page, ADMIN.name);
	await expect(carryOn.or(menu)).toBeVisible();
	if (await carryOn.isVisible()) {
		await expect(page.getByText('Everything that was already here is now yours')).toBeVisible();
		await carryOn.click();
	}
	await expect(menu).toBeVisible();
	await expect(page).not.toHaveURL(/\/(setup|login)/);
});

test('setup cannot be run again', async ({ page }) => {
	await page.goto('/setup');
	// Signed in already, so the guard moves on; the API itself refuses a second setup.
	await expect(page).not.toHaveURL(/\/setup/);
	const res = await page.request.post('/api/v1/auth/setup', {
		data: { username: 'second', display_name: 'Second', password: 'second-admin-pass-1' }
	});
	expect(res.status()).toBe(409);
});

test('signs out, and a wrong password is refused with a plain message', async ({ page }) => {
	await startSignedOut(page);
	await signInThroughForm(page, ADMIN.username, 'definitely-not-it-1');
	await expect(page.getByText('Incorrect username or password.')).toBeVisible();
	await expect(page).toHaveURL(/\/login/);

	// The same message for an account that does not exist.
	await signInThroughForm(page, 'nobody-here', 'definitely-not-it-1');
	await expect(page.getByText('Incorrect username or password.')).toBeVisible();

	await signInThroughForm(page, ADMIN.username, ADMIN.password);
	await expect(accountMenu(page, ADMIN.name)).toBeVisible();
	await expect(page).not.toHaveURL(/\/login/);

	await signOut(page, ADMIN.name);
	await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
});

test('the sign-in page says what to do about a forgotten password', async ({ page }) => {
	await startSignedOut(page);
	const help = page.getByTestId('forgot-password');
	await expect(help.getByText('Forgot your password?')).toBeVisible();
	await expect(help.getByText('Ask your administrator')).toBeHidden();

	await help.getByText('Forgot your password?').click();
	await expect(
		help.getByText('Ask your administrator to set a new password for you')
	).toBeVisible();
	await expect(help.getByText('menagerist identity account reset-password')).toBeVisible();
	await page.screenshot({ path: test.info().outputPath('login-forgot-password.png') });
	await page.setViewportSize({ width: 390, height: 844 });
	await expect(help.getByText('menagerist identity account reset-password')).toBeVisible();
	await page.screenshot({ path: test.info().outputPath('login-forgot-password-phone.png') });
});

test('an invalid session sends you to sign in and back to the page you wanted', async ({
	page,
	context
}) => {
	await startSignedOut(page);
	await signInThroughForm(page, ADMIN.username, ADMIN.password);
	await expect(accountMenu(page, ADMIN.name)).toBeVisible();

	const sessionCookies = (await context.cookies(baseURL)).filter(
		(c) => c.name === 'menagerist-session'
	);
	expect(sessionCookies).toHaveLength(1);
	await context.addCookies(
		sessionCookies.map((c) => ({ ...c, value: 'not-a-real-session-token' }))
	);

	await page.goto('/collections');
	await expect(page).toHaveURL(/\/login\?next=%2Fcollections$/);

	await signInThroughForm(page, ADMIN.username, ADMIN.password);
	await expect(page).toHaveURL(/\/collections$/);
	await expect(accountMenu(page, ADMIN.name)).toBeVisible();
});

test('a new account must choose its own password before carrying on', async ({ page }) => {
	const admin = await adminApi();
	newcomer = await createUserViaApi(admin, baseURL, {
		prefix: 'newcomer',
		keepStartingPassword: true
	});
	member = await createUserViaApi(admin, baseURL, { prefix: 'member' });
	await admin.dispose();

	await startSignedOut(page);
	await signInThroughForm(page, newcomer.username, newcomer.password);

	await expect(page).toHaveURL(/\/settings\/account$/);
	await expect(page.getByText('Choose a new password')).toBeVisible();

	// Other pages bounce back to the account page until the password is changed.
	await page.goto('/items');
	await expect(page).toHaveURL(/\/settings\/account$/);

	const next = 'a-brand-new-password-9';
	await page.getByLabel('Current password').fill(newcomer.password);
	await page.getByLabel('New password', { exact: true }).fill(next);
	await page.getByLabel('Confirm new password').fill(next);
	await page.getByRole('button', { name: 'Change password' }).click();

	await expect(page.getByText('Password changed')).toBeVisible();
	await expect(page).toHaveURL(/\/$/);
	await expect(accountMenu(page, newcomer.displayName)).toBeVisible();

	await page.goto('/items');
	await expect(page).toHaveURL(/\/items$/);

	// The new password works at the next sign-in.
	await signOut(page, newcomer.displayName);
	await signInThroughForm(page, newcomer.username, next);
	await expect(accountMenu(page, newcomer.displayName)).toBeVisible();
});

test('a member does not see the Users page', async ({ page }) => {
	await startSignedOut(page);
	await signInThroughForm(page, member.username, member.password);
	await expect(accountMenu(page, member.displayName)).toBeVisible();

	await accountMenu(page, member.displayName).click();
	await expect(page.getByRole('menuitem', { name: 'Account' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: 'Administration' })).toHaveCount(0);
	await page.keyboard.press('Escape');

	await page.goto('/admin/users');
	await expect(page.getByText('Only administrators can manage users.')).toBeVisible();
});

test('an administrator sees the Users page', async ({ page }) => {
	await startSignedOut(page);
	await signInThroughForm(page, ADMIN.username, ADMIN.password);
	await accountMenu(page, ADMIN.name).click();
	await page.getByRole('menuitem', { name: 'Administration' }).click();
	await expect(page).toHaveURL(/\/admin$/);
	await page.getByRole('main').getByRole('link', { name: /Users/ }).click();
	await expect(page).toHaveURL(/\/admin\/users$/);
	await expect(page.getByRole('table', { name: 'Users' })).toContainText(member.username);
});

test('signing out ends the session: the protected page asks you to sign in again', async ({
	page
}) => {
	await startSignedOut(page);
	await signInThroughForm(page, ADMIN.username, ADMIN.password);
	await expect(accountMenu(page, ADMIN.name)).toBeVisible();
	await page.goto('/items');
	await expect(accountMenu(page, ADMIN.name)).toBeVisible();

	await signOut(page, ADMIN.name);
	await page.goto('/items');
	await expect(page).toHaveURL(/\/login\?next=%2Fitems$/);
	await page.reload();
	await expect(page).toHaveURL(/\/login\?next=%2Fitems$/);

	const res = await page.request.get('/api/v1/nodes');
	expect(res.status()).toBe(401);
});
