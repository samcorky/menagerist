import { expect, request, apiSessionOptions, test } from './fixtures';
import { asUser, createUserViaApi } from './helpers';

/**
 * After a long absence Home says what changed that the person did not do themselves.
 * The server's clock cannot be moved, so the browser's is: seven hours on.
 */
test('Home says what changed while the person was away, until it is dismissed', async ({
	browser,
	workerBaseURL,
	workerSession
}) => {
	test.setTimeout(180_000);
	const adminApi = await request.newContext(apiSessionOptions(workerBaseURL, workerSession));
	const member = await createUserViaApi(adminApi, workerBaseURL, { prefix: 'since-summary' });
	await adminApi.dispose();
	const person = await asUser(browser, member);
	const { page } = person;
	try {
		// A first visit has nothing to report, and notes that the person was here.
		await page.goto('/');
		await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
		await expect(page.getByTestId('since-summary')).toHaveCount(0);
		await expect
			.poll(async () => {
				const kept = await person.request.get('/api/v1/me/memory');
				const lists = ((await kept.json()) as { lists: Record<string, unknown[]> }).lists;
				return lists['home.last_here']?.length;
			})
			.toBe(1);

		// While they are away, something that is not their own edit adds items.
		const made = await person.request.post('/api/v1/me/tokens', {
			data: { name: 'Importer', password: member.password, grants: ['graph:item:write'] }
		});
		expect(made.status(), await made.text()).toBe(201);
		const { token } = (await made.json()) as { token: string };
		for (const name of ['Alien', 'Aliens', 'Predator']) {
			const item = await request.newContext({ baseURL: workerBaseURL });
			const created = await item.post('/api/v1/nodes', {
				headers: { Authorization: `Bearer ${token}` },
				data: { name }
			});
			expect(created.status(), await created.text()).toBe(201);
			await item.dispose();
		}

		// Seven hours later, the summary says so.
		// (From a blank page, so the old one does not see its clock jump.)
		await page.goto('about:blank');
		await page.clock.install({ time: new Date(Date.now() + 7 * 60 * 60 * 1000) });
		await page.goto('/');
		const summary = page.getByTestId('since-summary');
		await expect(summary).toBeVisible();
		await expect(summary.getByText('Since you were last here')).toBeVisible();
		await expect(
			summary.getByRole('link', { name: '3 items added with an access token' })
		).toBeVisible();

		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/since-desktop.png` });
		if (shots) {
			await page.setViewportSize({ width: 390, height: 844 });
			await page.screenshot({ path: `${shots}/since-phone.png` });
			await page.setViewportSize({ width: 1280, height: 800 });
		}

		// It stays through a reload, and its line opens the items, the newest change first.
		await page.reload();
		await expect(summary).toBeVisible();
		await summary.getByRole('link', { name: '3 items added with an access token' }).click();
		await expect(page).toHaveURL(/\/items\?/);
		await page.goto('/');
		await expect(summary).toBeVisible();

		// Dismissed, it is gone, and does not come back on the next visit.
		await summary.getByRole('button', { name: 'Dismiss' }).click();
		await expect(summary).toHaveCount(0);
		await expect
			.poll(async () => {
				const kept = await person.request.get('/api/v1/me/memory');
				const lists = ((await kept.json()) as { lists: Record<string, unknown[]> }).lists;
				return lists['home.summary_dismissed']?.length;
			})
			.toBe(1);
		await page.reload();
		await expect(page.getByRole('link', { name: 'Home', exact: true })).toBeVisible();
		await expect(summary).toHaveCount(0);
	} finally {
		await person.context.close();
	}
});
