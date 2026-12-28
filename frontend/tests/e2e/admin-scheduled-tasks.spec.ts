import { expect, request, apiSessionOptions, test } from './fixtures';
import { asUser, createUserViaApi } from './helpers';

/**
 * Scheduled tasks: an administrator sees what runs in the background, starts a task by hand
 * and watches the worker carry it out. Every e2e backend has a worker beside it.
 */
test.describe.configure({ mode: 'serial' });

const TASK = 'Clear expired sign-ins';

test('an administrator starts a task and sees the worker finish it', async ({ page }) => {
	await page.goto('/admin');
	await page.locator('main a[href="/admin/scheduled-tasks"]').click();
	await expect(page.getByRole('heading', { name: 'Scheduled tasks', exact: true })).toBeVisible();

	const table = page.getByRole('table', { name: 'Scheduled tasks' });
	const row = table.getByRole('row').filter({
		has: page.getByRole('rowheader', { name: TASK })
	});
	await expect(
		row.getByText('Removes expired sessions, access tokens and remembered devices.')
	).toBeVisible();

	await row.getByRole('button', { name: `Run ${TASK} now` }).click();
	await expect(
		page.getByText("Started. It will run as soon as it's this task's turn.")
	).toBeVisible();

	// The worker picks it up and finishes it; the page follows without a reload, and the
	// row's last run shows the outcome.
	await expect(row.getByText('Finished', { exact: true })).toBeVisible({ timeout: 30_000 });
	await row.getByRole('button', { name: `Recent runs of ${TASK}` }).click();
	const runs = page.getByRole('list', { name: `Recent runs of ${TASK}` });
	await expect(runs.getByRole('listitem')).toHaveCount(1);
	await expect(runs.getByText('Started by an administrator')).toBeVisible();

	// Nothing is left running, so the task can be started again.
	await expect(row.getByRole('button', { name: `Run ${TASK} now` })).toBeEnabled();

	// The finished run survives a reload.
	await page.reload();
	await expect(
		table
			.getByRole('row')
			.filter({ has: page.getByRole('rowheader', { name: TASK }) })
			.getByText('Finished', { exact: true })
	).toBeVisible();
});

test('an administrator changes a schedule from the table and puts it back', async ({ page }) => {
	await page.goto('/admin/scheduled-tasks');
	const table = page.getByRole('table', { name: 'Scheduled tasks' });
	const row = table.getByRole('row').filter({
		has: page.getByRole('rowheader', { name: TASK })
	});

	await row.getByRole('button', { name: `Change schedule of ${TASK}` }).click();
	await expect(page.getByRole('dialog', { name: 'Change schedule' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Save schedule' })).toBeDisabled();

	await page.getByRole('button', { name: 'Cron', exact: true }).click();
	await page.getByRole('textbox', { name: `Schedule for ${TASK}`, exact: true }).fill('17 4 * * *');
	await page.getByRole('button', { name: 'Save schedule' }).click();
	await expect(page.getByText('Schedule saved')).toBeVisible();
	await expect(row.getByText(/04:17/)).toBeVisible();

	// Putting it back to the default removes the override.
	await row.getByRole('button', { name: `Change schedule of ${TASK}` }).click();
	await page.getByRole('button', { name: 'Reset to default' }).click();
	await expect(page.getByText('Schedule reset to its default')).toBeVisible();
	await expect(row.getByText(/04:17/)).toHaveCount(0);
});

test('a refresh that was already on its way does not undo a saved schedule', async ({ page }) => {
	await page.clock.install();
	await page.goto('/admin/scheduled-tasks');
	const row = page
		.getByRole('table', { name: 'Scheduled tasks' })
		.getByRole('row')
		.filter({ has: page.getByRole('rowheader', { name: TASK }) });
	await expect(row.getByText(/04:15/).first()).toBeVisible();

	// Hold the next refresh's answer, read before the save, until after the save.
	let release = () => {};
	const released = new Promise<void>((resolve) => (release = resolve));
	let held = false;
	let heldDone = Promise.resolve();
	await page.route(/\/api\/v1\/scheduling\/jobs(\?.*)?$/, async (route) => {
		if (held) return route.continue();
		held = true;
		let done = () => {};
		heldDone = new Promise<void>((resolve) => (done = resolve));
		const stale = await route.fetch();
		await released;
		await route.fulfill({ response: stale });
		done();
	});
	await page.clock.runFor(31_000);
	await expect.poll(() => held).toBe(true);

	await row.getByRole('button', { name: `Change schedule of ${TASK}` }).click();
	await page.getByRole('button', { name: 'Cron', exact: true }).click();
	await page.getByRole('textbox', { name: `Schedule for ${TASK}`, exact: true }).fill('17 4 * * *');
	await page.getByRole('button', { name: 'Save schedule' }).click();
	await expect(row.getByText(/04:17/).first()).toBeVisible();

	release();
	await heldDone;
	await expect(row.getByText(/04:17/).first()).toBeVisible();
	await expect(row.getByText(/04:15/)).toHaveCount(0);

	await page.unroute(/\/api\/v1\/scheduling\/jobs(\?.*)?$/);
	await row.getByRole('button', { name: `Change schedule of ${TASK}` }).click();
	await page.getByRole('button', { name: 'Reset to default' }).click();
	await expect(row.getByText(/04:15/).first()).toBeVisible();
});

test('a task with options asks for them, runs as a dry run and says what it found', async ({
	page
}) => {
	const task = 'Permanently remove old deleted items';
	await page.goto('/admin/scheduled-tasks');
	const row = page
		.getByRole('table', { name: 'Scheduled tasks' })
		.getByRole('row')
		.filter({ has: page.getByRole('rowheader', { name: task }) });

	await row.getByRole('button', { name: `Run ${task} now` }).click();
	const dialog = page.getByRole('dialog', { name: `Run "${task}" now` });
	await expect(dialog).toBeVisible();
	// By hand this task can only count: the dry run is fixed, not offered as a choice.
	await expect(dialog.getByText('Started by hand, it runs with Dry run: Yes.')).toBeVisible();
	await expect(dialog.getByText('Dry run', { exact: true })).toHaveCount(0);
	await dialog.getByLabel('Older than (days)').fill('7');

	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/job-options-desktop.png` });

	const started = page.waitForResponse((r) => /\/scheduling\/jobs\/[^/]+\/run$/.test(r.url()));
	await dialog.getByRole('button', { name: 'Run now' }).click();
	const response = await started;
	expect(response.status(), await response.text()).toBe(202);
	await expect(
		page.getByText("Started. It will run as soon as it's this task's turn.")
	).toBeVisible();
	await expect(row.getByText('Finished', { exact: true })).toBeVisible({ timeout: 30_000 });

	await row.getByRole('button', { name: `Recent runs of ${task}` }).click();
	const runs = page.getByRole('list', { name: `Recent runs of ${task}` });
	await expect(runs.getByText('Run with Dry run: Yes, Older than (days): 7')).toBeVisible();
	await expect(runs.getByText(/deleted more than 7 days ago/)).toBeVisible();
	if (shots) {
		await runs.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/job-options-history-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await runs.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/job-options-history-phone.png` });
	}
});

test('a heavy task asks before it runs and is never scheduled', async ({ page }) => {
	const heavy = 'Rebuild thumbnails';
	await page.goto('/admin/scheduled-tasks');
	const row = page
		.getByRole('table', { name: 'Scheduled tasks' })
		.getByRole('row')
		.filter({ has: page.getByRole('rowheader', { name: heavy }) });
	await expect(row.getByText('Only when started', { exact: true })).toBeVisible();
	await expect(row.getByRole('button', { name: `Change schedule of ${heavy}` })).toHaveCount(0);

	// Cancelling leaves it alone.
	await row.getByRole('button', { name: `Run ${heavy} now` }).click();
	const dialog = page.getByRole('dialog', { name: `Run "${heavy}" now?` });
	await expect(dialog).toBeVisible();
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toHaveCount(0);
	await expect(row.getByText('Never run', { exact: true })).toBeVisible();

	// Confirming starts it and the worker finishes it.
	await row.getByRole('button', { name: `Run ${heavy} now` }).click();
	await page
		.getByRole('dialog', { name: `Run "${heavy}" now?` })
		.getByRole('button', { name: 'Run now' })
		.click();
	await expect(row.getByText('Finished', { exact: true })).toBeVisible({ timeout: 30_000 });
});

test('a column header sorts the tasks, and a task with nothing to compare stays last', async ({
	page
}) => {
	await page.goto('/admin/scheduled-tasks');
	const table = page.getByRole('table', { name: 'Scheduled tasks' });
	const titles = async () =>
		table
			.getByRole('rowheader')
			.evaluateAll((cells) =>
				cells.map((cell) => (cell.querySelector('.font-medium')?.textContent ?? '').trim())
			);
	const task = table.getByRole('columnheader', { name: 'Task' });
	await expect(task.getByRole('button')).toBeVisible();
	// With no sort the server lists them by title, so that is the order to compare with.
	const unsorted = await titles();
	expect(unsorted.length).toBeGreaterThan(2);

	await task.getByRole('button').click();
	await expect(task).toHaveAttribute('aria-sort', 'ascending');
	expect(await titles()).toEqual(unsorted);

	await task.getByRole('button').click();
	await expect(task).toHaveAttribute('aria-sort', 'descending');
	await expect.poll(titles).toEqual([...unsorted].reverse());

	// The third click goes back to the server's own order.
	await task.getByRole('button').click();
	await expect(task).toHaveAttribute('aria-sort', 'none');
	await expect.poll(titles).toEqual(unsorted);

	// A task with no next run (one you start by hand, or that is not scheduled) comes last
	// either way, so the last row has no time to show.
	const next = table.getByRole('columnheader', { name: 'Next run' });
	for (const order of ['ascending', 'descending']) {
		await next.getByRole('button').click();
		await expect(next).toHaveAttribute('aria-sort', order);
		const last = table.getByRole('row').last();
		await expect(last.getByText(/Runs when you start it|Not scheduled/)).toBeVisible();
	}
});

test('the page keeps internal wording out of sight', async ({ page }) => {
	await page.goto('/admin/scheduled-tasks');
	await expect(page.getByRole('heading', { name: 'Scheduled tasks', exact: true })).toBeVisible();
	await expect(page.getByText('backup.create')).toHaveCount(0);
	await expect(page.getByText(/\bworker\b/i)).toHaveCount(0);
	await expect(page.getByText(/\bcron\b/i)).toHaveCount(0);
});

test('a member cannot see or reach scheduled tasks', async ({
	browser,
	workerBaseURL,
	workerSession
}) => {
	const adminApi = await request.newContext(apiSessionOptions(workerBaseURL, workerSession));
	const member = await createUserViaApi(adminApi, workerBaseURL, { prefix: 'tasks-member' });
	await adminApi.dispose();

	const memberSession = await asUser(browser, member);
	await memberSession.page.goto('/admin');
	await expect(memberSession.page.locator('a[href="/admin/scheduled-tasks"]')).toHaveCount(0);

	await memberSession.page.goto('/admin/scheduled-tasks');
	await expect(
		memberSession.page.getByText('Only administrators can access this area.')
	).toBeVisible();
	await memberSession.context.close();
});

const PROGRESS = {
	phases: [
		{
			key: 'database',
			label: 'Saving your collection',
			state: 'done',
			done: 4,
			total: 4,
			unit: 'count'
		},
		{
			key: 'media',
			label: 'Saving photos and files',
			state: 'running',
			done: 3,
			total: 10,
			unit: 'count'
		}
	],
	message: null,
	percent: 55,
	outcome: 'running'
};

/** Answer the task list with one task's runs replaced, leaving everything else real. */
async function withRuns(
	page: import('@playwright/test').Page,
	patch: (job: Record<string, unknown>) => void
) {
	await page.route(/\/api\/v1\/scheduling\/jobs(\?.*)?$/, async (route) => {
		const response = await route.fetch();
		const jobs = (await response.json()) as Record<string, unknown>[];
		const target = jobs.find((job) => job.title === TASK);
		if (target) patch(target);
		await route.fulfill({ response, json: jobs });
	});
}

test('a running task shows a bar and the phase it is in', async ({ page }) => {
	await withRuns(page, (job) => {
		job.active_run = {
			id: '0198f3a2-7c1e-7a4b-9d2e-5b6c8f1a2b3c',
			job_key: job.job_key,
			status: 'running',
			scheduled_for: '2026-11-07T03:00:00Z',
			created_at: '2026-11-07T03:00:00Z',
			started_at: '2026-11-07T03:00:02Z',
			finished_at: null,
			error: null,
			requested_by: null,
			progress: PROGRESS
		};
	});
	await page.goto('/admin/scheduled-tasks');
	const row = page
		.getByRole('table', { name: 'Scheduled tasks' })
		.getByRole('row')
		.filter({ has: page.getByRole('rowheader', { name: TASK }) });
	const bar = row.getByRole('progressbar', { name: `Progress of ${TASK}` });
	await expect(bar).toHaveAttribute('aria-valuenow', '55');
	await expect(row.getByText('Saving photos and files (3 of 10)')).toBeVisible();
});

test('a task that did not finish says where it stopped', async ({ page }) => {
	await withRuns(page, (job) => {
		job.active_run = null;
		job.last_run = {
			id: '0198f3a2-7c1e-7a4b-9d2e-5b6c8f1a2b3d',
			job_key: job.job_key,
			status: 'failed',
			scheduled_for: '2026-11-07T03:00:00Z',
			created_at: '2026-11-07T03:00:00Z',
			started_at: '2026-11-07T03:00:02Z',
			finished_at: '2026-11-07T03:00:30Z',
			error: 'boom',
			requested_by: null,
			progress: { ...PROGRESS, outcome: 'failed' }
		};
	});
	await page.goto('/admin/scheduled-tasks');
	const row = page
		.getByRole('table', { name: 'Scheduled tasks' })
		.getByRole('row')
		.filter({ has: page.getByRole('rowheader', { name: TASK }) });
	await expect(row.getByText("Didn't finish")).toBeVisible();
	await expect(row.getByText('Stopped while saving photos and files')).toBeVisible();
	await expect(row.getByRole('progressbar')).toHaveCount(0);
});

test('the source check by hand checks every item and says what it queued and left', async ({
	page
}) => {
	const task = 'Check linked items against their sources';
	await page.goto('/admin/scheduled-tasks');
	const row = page
		.getByRole('table', { name: 'Scheduled tasks' })
		.getByRole('row')
		.filter({ has: page.getByRole('rowheader', { name: task }) });

	await row.getByRole('button', { name: `Run ${task} now` }).click();
	const dialog = page.getByRole('dialog', { name: `Run "${task}" now` });
	// By hand the six-day window does not apply: every item is checked.
	await expect(dialog.getByText('Started by hand, it runs with Every item: Yes.')).toBeVisible();
	await dialog.getByRole('button', { name: 'Run now' }).click();
	await expect(row.getByText('Finished', { exact: true })).toBeVisible({ timeout: 30_000 });

	await row.getByRole('button', { name: `Recent runs of ${task}` }).click();
	const runs = page.getByRole('list', { name: `Recent runs of ${task}` });
	await expect(runs.getByText(/^Queued (no runs|fill runs|scans)/)).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await runs.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/source-check-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await runs.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/source-check-phone.png` });
	}
});
