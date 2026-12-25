import { expect, request, apiSessionOptions, test, type Page } from './fixtures';
import { asUser, createUserViaApi } from './helpers';

/** Records every /detail request and every 4xx answer the page causes (the sign-in probe aside). */
function watchNetwork(page: Page) {
	const detailRequests: string[] = [];
	const forbidden: string[] = [];
	page.on('request', (req) => {
		if (req.url().includes('/detail')) detailRequests.push(req.url());
	});
	page.on('response', (res) => {
		if (res.status() === 403) forbidden.push(res.url());
	});
	return { detailRequests, forbidden };
}

async function expectPublicView(page: Page) {
	await expect(page.getByRole('heading', { name: 'System status' })).toBeVisible();
	await expect(page.getByText('All systems operational')).toBeVisible();
	await expect(page.getByText(/Last checked at/)).toBeVisible();
	await expect(page.getByText(/^Menagerist v\d/)).toBeVisible();
	await expect(page.getByTestId('status-build-link')).toHaveCount(0);
	await expect(page.getByText('Migration', { exact: true })).toHaveCount(0);
	await expect(page.getByText('Commit', { exact: true })).toHaveCount(0);
	await expect(page.getByText('Database', { exact: true })).toHaveCount(0);
}

test('a signed-out visitor sees only the overall state and the version', async ({
	browser,
	workerBaseURL
}) => {
	const context = await browser.newContext({
		baseURL: workerBaseURL,
		storageState: { cookies: [], origins: [] },
		extraHTTPHeaders: {}
	});
	const page = await context.newPage();
	const network = watchNetwork(page);

	await page.goto('/status');
	await expect(page).toHaveURL(/\/status$/);
	await expectPublicView(page);
	await expect(page.getByRole('link', { name: 'Settings' })).toHaveCount(0);
	await expect(page.getByRole('button', { name: /Account menu/ })).toHaveCount(0);

	await page.getByRole('button', { name: 'Refresh status' }).click();
	await expect(page.getByText('All systems operational')).toBeVisible();

	expect(network.detailRequests).toEqual([]);
	expect(network.forbidden).toEqual([]);

	await page.getByRole('link', { name: 'Sign in' }).click();
	await expect(page).toHaveURL(/\/login\?next=%2Fstatus$/);
	await context.close();
});

test('a member sees the public view and causes no forbidden answers', async ({
	browser,
	workerBaseURL,
	workerSession
}) => {
	const adminApi = await request.newContext(apiSessionOptions(workerBaseURL, workerSession));
	const member = await createUserViaApi(adminApi, workerBaseURL, { prefix: 'statusmember' });
	await adminApi.dispose();

	const { page, context } = await asUser(browser, member);
	const network = watchNetwork(page);
	await page.goto('/status');
	await expectPublicView(page);

	await page.getByRole('button', { name: 'Refresh status' }).click();
	await expect(page.getByText('All systems operational')).toBeVisible();
	expect(network.detailRequests).toEqual([]);
	expect(network.forbidden).toEqual([]);
	await context.close();
});

test('an administrator also sees the checks and a link to the build', async ({ page }) => {
	const network = watchNetwork(page);
	await page.goto('/status');

	await expect(page.getByText('All systems operational')).toBeVisible();
	await expect(page.getByTestId('status-build-link')).toBeVisible();
	await expect(page.getByText('Database', { exact: true })).toBeVisible();

	// Healthy groups start collapsed, and the build is on the About page.
	await expect(page.locator('.status-check-detail:visible')).toHaveCount(0);
	await expect(page.getByText('Migration', { exact: true })).toHaveCount(0);
	const group = page.getByRole('button', { name: /^Show details for / }).first();
	await group.click();
	await expect(page.locator('.status-check-detail').first()).toBeVisible();
	await expect(page.getByRole('button', { name: /^Hide details for / }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: 'Sign in' })).toHaveCount(0);
	await expect(page.getByRole('link', { name: 'Settings' }).first()).toBeAttached();
	expect(network.detailRequests.length).toBeGreaterThanOrEqual(2);
	expect(network.forbidden).toEqual([]);
});

test('an administrator sees how much the database and the media take up', async ({ page }) => {
	const shots = process.env.SHOTS_DIR;
	for (const [name, width, height] of [
		['desktop', 1280, 900],
		['phone', 360, 740]
	] as const) {
		await page.setViewportSize({ width, height });
		await page.goto('/status');
		await page.getByRole('button', { name: 'Show details for Database' }).click();
		await page.getByRole('button', { name: 'Show details for Storage' }).click();

		const details = page.locator('.status-check-detail:visible');
		await expect(details.filter({ hasText: /^\s*Size/ })).toContainText(/\d+\.\d [KMGT]iB/);
		await expect(details.filter({ hasText: 'Original Files Size' })).toContainText(
			/\d ([KMGT]i)?B/
		);
		if (shots) {
			// Tall enough for both groups at once, and only when they have finished opening.
			await page.setViewportSize({ width, height: 3000 });
			await expect(details.filter({ hasText: 'Original Files Size' })).toBeInViewport({
				ratio: 0.95
			});
			await expect(details.filter({ hasText: /^\s*Size/ })).toBeInViewport({ ratio: 0.95 });
			await page.screenshot({ path: `${shots}/status-${name}.png` });
		}
	}
});

test('selecting a check highlights it until the page is clicked elsewhere', async ({ page }) => {
	await page.goto('/status');
	await expect(page.getByTestId('status-build-link')).toBeVisible();

	// The group is collapsed; selecting its segment opens it.
	await expect(page.locator('.status-check-detail:visible')).toHaveCount(0);
	const segment = page.locator('a[data-status-check-link]').first();
	await expect(segment).toBeVisible();
	const targetId = (await segment.getAttribute('href'))?.slice(1);
	expect(targetId).toBeTruthy();

	await segment.click();

	const detail = page.locator(`#${targetId}`);
	await expect(page).toHaveURL(new RegExp(`#${targetId}$`));
	await expect(detail).toHaveClass(/status-check-highlighted/);
	await expect
		.poll(() => detail.evaluate((element) => element === document.activeElement))
		.toBe(true);

	await page.getByRole('heading', { name: 'System status' }).click();

	await expect(page).toHaveURL(/\/status$/);
	await expect(detail).not.toHaveClass(/status-check-highlighted/);
	await expect
		.poll(() => detail.evaluate((element) => element === document.activeElement))
		.toBe(false);
	await expect(detail).toHaveCSS('outline-style', 'none');
});

test('an administrator sees the update card and nothing contacts GitHub until asked', async ({
	page
}) => {
	const checks: string[] = [];
	page.on('request', (req) => {
		if (req.method() === 'POST' && req.url().includes('/system/version/check')) {
			checks.push(req.url());
		}
	});

	await page.goto('/status');
	await expect(page.getByText('Updates', { exact: true })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Check now' })).toBeVisible();

	await page.getByRole('button', { name: 'Refresh status' }).click();
	await expect(page.getByText('Updates', { exact: true })).toBeVisible();

	// Viewing and refreshing only read the stored result.
	expect(checks).toEqual([]);
});

test('Check now asks for a check and then shows the stored answer', async ({ page }) => {
	// The real answer is stood in for, so the test never reaches the network.
	let checked = false;
	await page.route('**/api/v1/system/version/check', async (route) => {
		checked = true;
		await route.fulfill({ status: 204 });
	});
	await page.route('**/api/v1/system/version/detail', async (route) => {
		const response = await route.fetch();
		const body = await response.json();
		await route.fulfill({
			response,
			json: {
				...body,
				release: checked
					? {
							channel: 'stable',
							provider: 'github',
							status: 'update_available',
							latest_version: '9.2099.1.0',
							url: 'https://github.com/o/r/releases/tag/9.2099.1.0',
							checked_at: '2099-01-02T03:00:00Z',
							last_attempt_at: '2099-01-02T03:00:00Z'
						}
					: { channel: 'stable', provider: 'github', status: 'unknown' }
			}
		});
	});

	await page.goto('/status');
	await expect(page.getByText('Not checked yet')).toBeVisible();

	await page.getByRole('button', { name: 'Check now' }).click();

	await expect(page.getByText('Update available')).toBeVisible();
	await expect(page.getByText('Version 9.2099.1.0 is available.')).toBeVisible();
	await expect(page.getByRole('link', { name: /Release notes/ })).toHaveAttribute(
		'href',
		'https://github.com/o/r/releases/tag/9.2099.1.0'
	);
});

const groupBars = (page: Page) =>
	page.getByRole('group', { name: /checks; select a segment to view its details/ });

test('the checks lay out in columns on a wide screen', async ({ page }) => {
	await page.setViewportSize({ width: 2048, height: 1152 });
	await page.goto('/status');
	await expect(groupBars(page).nth(1)).toBeVisible();
	// The cards flow down one column and then the next, so look for a card to the right of the first.
	const boxes = await groupBars(page).evaluateAll((bars) =>
		bars.map((bar) => {
			const { x, width } = bar.getBoundingClientRect();
			return { x, width };
		})
	);
	const [first] = boxes;
	expect(boxes.some((box) => box.x > first.x + first.width / 2)).toBe(true);
});

test('the checks stack in one column on a narrow screen', async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 1000 });
	await page.goto('/status');
	await expect(groupBars(page).nth(1)).toBeVisible();
	const first = await groupBars(page).nth(0).boundingBox();
	const second = await groupBars(page).nth(1).boundingBox();
	expect(Math.abs(second!.x - first!.x)).toBeLessThan(8);
	expect(second!.y).toBeGreaterThan(first!.y);
});

test('the Status page links to the build details on the About page', async ({ page }) => {
	await page.goto('/status');

	await page.getByTestId('status-build-link').getByRole('link', { name: 'About page' }).click();

	await expect(page).toHaveURL(/\/settings\/about$/);
	await expect(page.getByTestId('about-build')).toContainText('Migration');
});

test('a warning row links to the page that explains it, and only safe addresses are links', async ({
	page,
	workerBaseURL
}) => {
	const row = (output: string, links: Record<string, string>, status = 'warn') => [
		{
			componentType: 'component',
			observedValue: 1,
			observedUnit: 'jobs',
			status,
			time: new Date().toISOString(),
			output,
			links
		}
	];
	await page.route('**/api/v1/system/health/ready/detail', async (route) => {
		const response = await route.fetch();
		const body = await response.json();
		await route.fulfill({
			response,
			json: {
				...body,
				status: 'warn',
				checks: {
					...body.checks,
					'scheduler:overdueJobs': row('Backup did not start at the scheduled time.', {
						related: `${workerBaseURL}/admin/scheduled-tasks`
					}),
					'scheduler:stuckJobs': row('Sync running for longer than expected.', {
						related: 'javascript:alert(1)'
					}),
					'scheduler:failingJobs': row('Purge failed on recent runs.', {
						related: 'https://docs.example.org/fix'
					})
				}
			}
		});
	});

	await page.goto('/status');
	// A group with a warning opens by itself.
	await expect(page.getByRole('button', { name: /Hide details for Scheduler/ })).toBeVisible();

	const inApp = page.getByRole('link', { name: 'View scheduled tasks' });
	await expect(inApp).toHaveAttribute('href', '/admin/scheduled-tasks');
	await expect(inApp).not.toHaveAttribute('target', '_blank');

	const external = page.getByRole('link', { name: /More information/ });
	await expect(external).toHaveAttribute('href', 'https://docs.example.org/fix');
	await expect(external).toHaveAttribute('target', '_blank');
	await expect(external).toHaveAttribute('rel', 'noopener');

	// The unsafe address is dropped, so that row has no link at all.
	await expect(page.locator('a[href^="javascript:"]')).toHaveCount(0);
	await expect(page.getByRole('link', { name: /More information/ })).toHaveCount(1);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await inApp.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/status-links-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await inApp.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/status-links-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await inApp.click();
	await expect(page).toHaveURL(/\/admin\/scheduled-tasks$/);
});

test('a job that has not succeeded for too long is a warning of its own', async ({
	page,
	workerBaseURL
}) => {
	await page.route('**/api/v1/system/health/ready/detail', async (route) => {
		const response = await route.fetch();
		const body = await response.json();
		await route.fulfill({
			response,
			json: {
				...body,
				status: 'warn',
				checks: {
					...body.checks,
					'scheduler:staleJobs': [
						{
							componentType: 'component',
							observedValue: 1,
							observedUnit: 'jobs',
							status: 'warn',
							time: new Date().toISOString(),
							output: 'Back up everything has not succeeded for longer than expected.',
							links: { related: `${workerBaseURL}/admin/scheduled-tasks` }
						}
					]
				}
			}
		});
	});

	await page.goto('/status');
	await expect(
		page.getByText('Back up everything has not succeeded for longer than expected.')
	).toBeVisible();
	await expect(page.getByRole('link', { name: 'View scheduled tasks' })).toHaveAttribute(
		'href',
		'/admin/scheduled-tasks'
	);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		const link = page.getByRole('link', { name: 'View scheduled tasks' });
		await link.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/stale-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await link.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/stale-phone.png` });
	}
});
