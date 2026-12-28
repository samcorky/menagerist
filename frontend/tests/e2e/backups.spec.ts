import { readFile } from 'node:fs/promises';
import { expect, test } from './fixtures';
import { asUser, createUserViaApi, uniqueName } from './helpers';

test('an administrator creates, verifies, downloads, uploads and deletes a backup', async ({
	page,
	request,
	isMobile
}) => {
	const label = uniqueName('Manual backup');
	const ids: string[] = [];
	try {
		await page.goto('/admin');
		await page
			.getByRole('main')
			.getByRole('link', { name: /Backups/ })
			.click();
		await expect(page.getByRole('heading', { name: 'Backups', exact: true })).toBeVisible();
		await expect(page.getByLabel('Backup label')).toHaveCount(0);
		await page.getByRole('button', { name: 'Create backup', exact: true }).click();
		await page.getByLabel('Backup label').fill(label);
		const created = page.waitForResponse(
			(res) => res.url().endsWith('/api/v1/backups') && res.request().method() === 'POST'
		);
		await page
			.getByRole('dialog')
			.getByRole('button', { name: 'Create backup', exact: true })
			.click();
		const archive = await (await created).json();
		ids.push(archive.id);
		// A table on desktop, a list of cards on a phone.
		const row = page
			.getByRole('table', { name: 'Backups', exact: true })
			.getByRole('row')
			.or(page.getByRole('list', { name: 'Backups', exact: true }).getByRole('listitem'))
			.filter({ hasText: label });
		await expect(row).toBeVisible();
		await row.getByRole('button', { name: 'Verify', exact: true }).click();
		await expect(row.getByRole('status', { name: 'Backup verified' })).toBeVisible();

		if (isMobile) {
			const overflow = await page.evaluate(
				() => document.documentElement.scrollWidth - document.documentElement.clientWidth
			);
			expect(overflow).toBeLessThanOrEqual(0);
			for (const name of ['Verify', 'Delete']) {
				const box = await row.getByRole('button', { name, exact: true }).boundingBox();
				expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
			}
		}

		const downloadEvent = page.waitForEvent('download');
		await row.getByRole('link', { name: 'Download', exact: true }).click();
		const download = await downloadEvent;
		const slug = label
			.toLowerCase()
			.replace(/[^a-z0-9]+/g, '-')
			.replace(/^-|-$/g, '');
		expect(download.suggestedFilename()).toBe(
			`menagerist-${slug}-${archive.created_at.slice(0, 10)}-${archive.id}.tar.gz`
		);
		const path = await download.path();
		expect(path).toBeTruthy();
		const bytes = await readFile(path!);
		expect([...bytes.subarray(0, 2)]).toEqual([0x1f, 0x8b]);

		await page.getByRole('button', { name: 'Upload backup', exact: true }).click();
		await page.getByLabel('Backup archive').setInputFiles({
			name: 'backup.tar.gz',
			mimeType: 'application/gzip',
			buffer: bytes
		});
		const uploaded = page.waitForResponse(
			(res) => res.url().endsWith('/api/v1/backups/upload') && res.request().method() === 'POST'
		);
		await page
			.getByRole('dialog')
			.getByRole('button', { name: 'Upload backup', exact: true })
			.click();
		ids.push((await (await uploaded).json()).id);
		await expect(row).toHaveCount(2);

		const first = row.first();
		await first.getByRole('button', { name: 'Delete', exact: true }).click();
		await page.getByRole('dialog').getByRole('button', { name: 'Cancel', exact: true }).click();
		await expect(row).toHaveCount(2);
		await first.getByRole('button', { name: 'Delete', exact: true }).click();
		await page
			.getByRole('dialog')
			.getByRole('button', { name: 'Delete backup', exact: true })
			.click();
		await expect(row).toHaveCount(1);
		await expect(page.getByRole('button', { name: 'Create backup', exact: true })).toBeFocused();
	} finally {
		for (const id of ids) await request.delete(`/api/v1/backups/${id}`);
	}
});

const backupList = /\/api\/v1\/backups(\?.*)?$/;

test('backup list failures can be retried and damaged uploads report an error', async ({
	page
}) => {
	// The list is read a page at a time, so the URL carries a query string.
	await page.route(backupList, (route) =>
		route.fulfill({
			status: 503,
			contentType: 'application/problem+json',
			body: JSON.stringify({ detail: 'Unavailable' })
		})
	);
	await page.goto('/admin/backups');
	await expect(page.getByRole('alert')).toBeVisible();
	await page.unroute(backupList);
	await page.getByRole('button', { name: /Retry|Try again/ }).click();
	await expect(page.getByRole('alert')).toHaveCount(0);
	await page.getByRole('button', { name: 'Upload backup', exact: true }).click();
	await page.getByLabel('Backup archive').setInputFiles({
		name: 'damaged.tar.gz',
		mimeType: 'application/gzip',
		buffer: Buffer.from('damaged')
	});
	await page
		.getByRole('dialog')
		.getByRole('button', { name: 'Upload backup', exact: true })
		.click();
	await expect(page.getByRole('alert')).toBeVisible();
});

test('old backups are cleared out after a look at what would go', async ({ page }) => {
	const backup = (id: string, label: string, day: number) => ({
		id,
		label,
		size: 3 * 1048576,
		created_at: `2026-12-${String(day).padStart(2, '0')}T04:00:00Z`,
		alembic_revision: 'head',
		app_version: '1.0.0'
	});
	const rows = [
		backup('b3', 'scheduled', 27),
		backup('b2', 'manual', 20),
		backup('b1', 'manual', 10)
	];
	let shown = rows;
	await page.route(backupList, (route) => route.fulfill({ json: shown }));
	const asked: { dry_run?: boolean }[] = [];
	const matched: (string | undefined)[] = [];
	await page.route('**/api/v1/backups/prune', async (route) => {
		const body = route.request().postDataJSON() as { dry_run?: boolean };
		asked.push(body);
		if (!body.dry_run) matched.push(route.request().headers()['if-match']);
		if (!body.dry_run) shown = rows.slice(0, 1);
		await route.fulfill({
			headers: { ETag: 'W/"preview"' },
			json: {
				deleted: ['b2', 'b1'],
				kept: ['b3'],
				freed_bytes: 6 * 1048576,
				orphans_removed: [],
				unreadable: [],
				user_exports_removed: []
			}
		});
	});

	await page.goto('/admin/backups');
	await page.getByRole('button', { name: 'Clear out old backups' }).click();
	const dialog = page.getByRole('dialog', { name: 'Clear out old backups' });
	await expect(dialog).toContainText('1 stays. These 2 go, freeing 6.0 MB');
	await expect(dialog.getByTestId('clear-list').getByRole('listitem')).toHaveCount(2);
	expect(asked).toEqual([{ dry_run: true }]);
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		const where = test.info().project.name === 'mobile' ? 'phone' : 'desktop';
		await page.waitForTimeout(600);
		await page.screenshot({ path: `${shots}/clear-out-${where}.png` });
	}

	await dialog.getByRole('button', { name: 'Delete 2 backups' }).click();

	await expect(page.getByText('Deleted 2 old backups, freeing 6.0 MB')).toBeVisible();
	await expect(dialog).toBeHidden();
	expect(asked).toEqual([{ dry_run: true }, {}]);
	expect(matched).toEqual(['W/"preview"']);
	await expect(page.getByText('manual')).toHaveCount(0);
});

test('when what would go has changed, nothing is deleted and the new list is shown', async ({
	page
}) => {
	let previews = 0;
	await page.route('**/api/v1/backups/prune', async (route) => {
		const body = route.request().postDataJSON() as { dry_run?: boolean };
		if (!body.dry_run)
			return route.fulfill({
				status: 412,
				contentType: 'application/problem+json',
				body: JSON.stringify({ title: 'RetentionChangedError', status: 412 })
			});
		previews += 1;
		await route.fulfill({
			json: {
				deleted: previews === 1 ? ['b1'] : ['b2', 'b1'],
				kept: ['b3'],
				freed_bytes: 1048576 * previews,
				orphans_removed: [],
				unreadable: [],
				user_exports_removed: []
			}
		});
	});
	await page.goto('/admin/backups');
	await page.getByRole('button', { name: 'Clear out old backups' }).click();
	const dialog = page.getByRole('dialog', { name: 'Clear out old backups' });
	await dialog.getByRole('button', { name: 'Delete 1 backup' }).click();

	await expect(dialog).toContainText('changed since they were listed, so none were deleted');
	await expect(dialog.getByRole('button', { name: 'Delete 2 backups' })).toBeVisible();
});

test('with nothing old enough, clearing out offers no delete', async ({ page }) => {
	await page.route('**/api/v1/backups/prune', (route) =>
		route.fulfill({
			json: {
				deleted: [],
				kept: [],
				freed_bytes: 0,
				orphans_removed: [],
				unreadable: [],
				user_exports_removed: []
			}
		})
	);
	await page.goto('/admin/backups');
	await page.getByRole('button', { name: 'Clear out old backups' }).click();
	const dialog = page.getByRole('dialog', { name: 'Clear out old backups' });
	await expect(dialog).toContainText('Nothing to clear out');
	await expect(dialog.getByRole('button', { name: /^Delete/ })).toHaveCount(0);
});

test('members cannot see backup controls or request the archive list', async ({
	page,
	browser,
	request,
	workerBaseURL
}) => {
	const member = await createUserViaApi(request, workerBaseURL, { prefix: 'backup-member' });
	const session = await asUser(browser, member);
	const archiveRequests: string[] = [];
	session.page.on('request', (req) => {
		if (new URL(req.url()).pathname.startsWith('/api/v1/backups')) archiveRequests.push(req.url());
	});
	try {
		await session.page.goto('/admin/backups');
		await expect(session.page.getByText('Only administrators can manage backups.')).toBeVisible();
		await expect(session.page.getByRole('button', { name: 'Create backup' })).toHaveCount(0);
		expect(archiveRequests).toEqual([]);
		await page.goto('/admin/backups');
		await expect(page.getByRole('heading', { name: 'Backups', exact: true })).toBeVisible();
	} finally {
		await session.context.close();
	}
});
