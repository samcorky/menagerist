import { apiSessionOptions, expect, request, test } from './fixtures';
import { asUser, createUserViaApi } from './helpers';

/** An empty account's home page offers to bring in an export from another Menagerist. */

test('a new account can bring in an export from its home page', async ({
	browser,
	workerBaseURL,
	workerSession
}) => {
	const admin = await request.newContext(apiSessionOptions(workerBaseURL, workerSession));
	const member = await createUserViaApi(admin, workerBaseURL, { prefix: 'bring-in' });
	await admin.dispose();
	const { page, context } = await asUser(browser, member);
	const shots = process.env.SHOTS_DIR;
	const where = process.env.SHOTS_PHONE ? 'phone' : 'desktop';
	if (shots && process.env.SHOTS_PHONE) await page.setViewportSize({ width: 360, height: 740 });
	const sent: string[] = [];
	await page.route('**/api/v1/me/import', (route) => {
		if (route.request().method() !== 'POST') return route.fallback();
		sent.push(route.request().headers()['content-type'] ?? '');
		return route.fulfill({ status: 204 });
	});

	await page.goto('/');
	await expect(page.getByRole('heading', { name: "You don't have any items yet" })).toBeVisible();
	const offer = page.getByRole('button', { name: 'Or bring in a Menagerist export' });
	await expect(offer).toBeVisible();
	if (shots) await page.screenshot({ path: `${shots}/empty-home-${where}.png` });
	await offer.click();
	const dialog = page.getByRole('dialog', { name: 'Bring in an export' });
	await expect(dialog.getByRole('button', { name: 'Bring in export' })).toBeDisabled();
	await dialog.getByLabel('Export file').setInputFiles({
		name: 'menagerist-export.tar.gz',
		mimeType: 'application/gzip',
		buffer: Buffer.from('archive')
	});
	if (shots) {
		await page.waitForTimeout(600);
		await page.screenshot({ path: `${shots}/bring-in-${where}.png` });
	}
	await dialog.getByRole('button', { name: 'Bring in export' }).click();

	await expect(page.getByText('Your export is in')).toBeVisible();
	await expect(dialog).toBeHidden();
	expect(sent).toEqual(['application/gzip']);
	await context.close();
});

test('an account with an item type but no items is not offered the import', async ({
	browser,
	workerBaseURL,
	workerSession
}) => {
	const admin = await request.newContext(apiSessionOptions(workerBaseURL, workerSession));
	const member = await createUserViaApi(admin, workerBaseURL, { prefix: 'bring-in-typed' });
	await admin.dispose();
	const session = await asUser(browser, member);
	const made = await session.request.post('/api/v1/node-types', {
		data: { slug: 'poster', label: 'Poster' }
	});
	expect(made.status(), await made.text()).toBe(201);
	const checked = session.page.waitForResponse(
		(r) => r.url().endsWith('/api/v1/me/import') && r.request().method() === 'GET'
	);

	await session.page.goto('/');

	expect(await (await checked).json()).toEqual({ possible: false });
	await expect(
		session.page.getByRole('heading', { name: "You don't have any items yet" })
	).toBeVisible();
	await expect(
		session.page.getByRole('button', { name: 'Or bring in a Menagerist export' })
	).toHaveCount(0);
	await session.context.close();
});
