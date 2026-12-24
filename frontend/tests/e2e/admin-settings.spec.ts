import { expect, test } from './fixtures';

/**
 * Instance settings: change a value, see it survive a reload, be refused a bad one,
 * and put it back. The worker's own backend and database make the change safe.
 */
test.describe.configure({ mode: 'serial' });

test('an administrator changes a setting, keeps it across a reload and resets it', async ({
	page
}) => {
	await page.goto('/admin');
	await page.locator('main a[href="/settings/server"]').click();
	await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible();

	const card = page.getByRole('listitem').filter({
		has: page.getByRole('heading', { name: 'Backups to keep', exact: true })
	});
	const field = page.getByLabel('Backups to keep', { exact: true });
	await expect(card.getByText('Default', { exact: true })).toBeVisible();
	await expect(card.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);

	await field.fill('3');
	await card.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(card.getByText('Changed here', { exact: true })).toBeVisible();
	await expect(card.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);

	await page.reload();
	await expect(page.getByLabel('Backups to keep', { exact: true })).toHaveValue('3');

	await card.getByRole('button', { name: 'Reset to default' }).click();
	await expect(
		page.locator('[data-sonner-toast]').getByText('Reset to default', { exact: true })
	).toBeVisible();
	await expect(card.getByText('Default', { exact: true })).toBeVisible();
	await expect(page.getByLabel('Backups to keep', { exact: true })).toHaveValue('7');
});

test('a value the rules refuse is explained next to the setting and nothing is saved', async ({
	page
}) => {
	await page.goto('/settings/server');
	const card = page.getByRole('listitem').filter({
		has: page.getByRole('heading', { name: 'Backups to keep', exact: true })
	});

	await page.getByLabel('Backups to keep', { exact: true }).fill('0');
	await card.getByRole('button', { name: 'Save', exact: true }).click();

	await expect(card.getByRole('alert')).toBeVisible();
	await page.reload();
	await expect(page.getByLabel('Backups to keep', { exact: true })).toHaveValue('7');
	await expect(card.getByText('Default', { exact: true })).toBeVisible();
});

test('discarding an edit puts the saved value back without saving', async ({ page }) => {
	await page.goto('/settings/server');
	const card = page.getByRole('listitem').filter({
		has: page.getByRole('heading', { name: 'Backups to keep', exact: true })
	});
	const field = page.getByLabel('Backups to keep', { exact: true });

	await field.fill('5');
	await card.getByRole('button', { name: 'Discard' }).click();

	await expect(field).toHaveValue('7');
	await expect(card.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);
});

test('one section shows at a time and the section is in the link', async ({ page }) => {
	await page.goto('/settings/server');
	const section = page.getByRole('navigation', { name: 'Settings sections' });
	await expect(page.getByRole('heading', { name: 'Backups', exact: true })).toBeVisible();
	await expect(page.getByLabel('Backups to keep', { exact: true })).toBeVisible();

	await section.getByRole('link', { name: /^Scheduled tasks/ }).click();
	await expect(page).toHaveURL(/\?section=scheduler/);
	await expect(page.getByRole('heading', { name: 'Scheduled tasks', exact: true })).toBeVisible();
	await expect(page.getByLabel('Backups to keep', { exact: true })).toHaveCount(0);
	await expect(section.getByRole('link', { name: /^Scheduled tasks/ })).toHaveAttribute(
		'aria-current',
		'page'
	);

	await page.goBack();
	await expect(page.getByLabel('Backups to keep', { exact: true })).toBeVisible();
});

test('a link to one setting opens its section and highlights it', async ({ page }) => {
	await page.goto('/settings/server#setting-backup.keep_last');
	const heading = page.getByRole('heading', { name: 'Backups to keep', exact: true });
	await expect(heading).toBeVisible();
	await expect(heading).toBeFocused();
	await expect(page.getByRole('listitem').filter({ has: heading })).toHaveClass(/bg-accent/);
});

test('an unknown section falls back to the first', async ({ page }) => {
	await page.goto('/settings/server?section=nope');
	await expect(page.getByLabel('Backups to keep', { exact: true })).toBeVisible();
});

test('Save and Discard only appear while a value differs from the saved one', async ({ page }) => {
	await page.goto('/settings/server');
	const row = page.getByRole('listitem').filter({
		has: page.getByRole('heading', { name: 'Backups to keep', exact: true })
	});
	const field = page.getByLabel('Backups to keep', { exact: true });

	await expect(row.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);
	await field.fill('5');
	await expect(row.getByRole('button', { name: 'Save', exact: true })).toHaveCount(1);
	await expect(row.getByRole('button', { name: 'Discard', exact: true })).toHaveCount(1);
	await field.fill('7');
	await expect(row.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);
});

test('the enrichment sources share one section, each under its own heading', async ({ page }) => {
	await page.goto('/settings/server?section=enrichment-sources');

	await expect(page.getByRole('heading', { name: 'Enrichment sources', level: 2 })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Open Library', level: 3 })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'TMDB', level: 3 })).toBeVisible();
	await expect(page.getByRole('link', { name: /Enrichment sources/ })).toHaveCount(1);
	await expect(page.getByRole('link', { name: /^TMDB/ })).toHaveCount(0);
});

test('each source is a panel headed by its switch, shut while it is off', async ({ page }) => {
	await page.goto('/settings/server?section=enrichment-sources');
	const panel = page.getByRole('group', { name: 'TMDB', exact: true });
	const header = panel.getByRole('heading', { name: /TMDB/, level: 3 });

	// Off by default: the switch is in the header and the rest is out of the way.
	await expect(header.getByText('Off', { exact: true })).toBeVisible();
	await expect(panel.getByRole('switch', { name: 'Turned on', exact: true })).toBeVisible();
	await expect(panel.getByLabel('Lookups a second', { exact: true })).toBeHidden();
	await expect(header.getByRole('button')).toHaveAttribute('aria-expanded', 'false');

	await header.getByRole('button').click();
	await expect(panel.getByLabel('Lookups a second', { exact: true })).toBeVisible();
	await expect(panel.getByTestId('clear-cache-tmdb')).toBeVisible();
	await header.getByRole('button').click();
	await expect(panel.getByLabel('Lookups a second', { exact: true })).toBeHidden();
});

test('turning a source on opens its panel after a save and shows it is on', async ({ page }) => {
	await page.goto('/settings/server?section=enrichment-sources');
	const panel = page.getByRole('group', { name: 'Wikidata', exact: true });
	const toggle = panel.getByRole('switch', { name: 'Turned on', exact: true });
	await toggle.click();
	await panel.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();

	await page.reload();
	await expect(
		panel.getByRole('heading', { level: 3 }).getByText('On', { exact: true })
	).toBeVisible();
	await expect(panel.getByLabel('Lookups a second', { exact: true })).toBeVisible();

	await panel.getByRole('button', { name: 'Reset to default' }).click();
	await expect(toggle).toHaveAttribute('aria-checked', 'false');
});

test('a link to a setting inside a shut panel opens it', async ({ page }) => {
	await page.goto(
		'/settings/server?section=enrichment-sources#setting-enrichment_musicbrainz.cache_ttl'
	);
	const panel = page.getByRole('group', { name: 'MusicBrainz', exact: true });

	await expect(panel.getByLabel('Keep lookups for amount', { exact: true })).toBeVisible();
	await expect(page.locator(String.raw`#setting-enrichment_musicbrainz\.cache_ttl`)).toBeFocused();
});

test('an administrator clears the cached lookups of one source or of all, and is told how many went', async ({
	page
}) => {
	await page.goto('/settings/server?section=enrichment-sources');

	await page
		.getByRole('group', { name: 'TMDB', exact: true })
		.getByRole('heading', { level: 3 })
		.getByRole('button')
		.click();
	await page.getByTestId('clear-cache-tmdb').click();
	// A fresh test database has nothing cached, and the message says so for that source only.
	await expect(page.getByText('TMDB had nothing cached')).toBeVisible();

	await page.getByTestId('clear-cache-all').click();
	await expect(page.getByText('No source had anything cached')).toBeVisible();
});

test('a person who may not clear a cache is offered no button for it', async ({ page }) => {
	await page.route('**/api/v1/me/permissions', async (route) => {
		const response = await route.fetch();
		const body = (await response.json()) as { permissions?: string[] };
		await route.fulfill({
			response,
			json: {
				...body,
				permissions: (body.permissions ?? []).filter((p) => p !== 'enrichment:cache:clear')
			}
		});
	});
	await page.goto('/settings/server?section=enrichment-sources');
	await expect(page.getByRole('heading', { name: 'TMDB', level: 3 })).toBeVisible();
	await page
		.getByRole('group', { name: 'TMDB', exact: true })
		.getByRole('heading', { level: 3 })
		.getByRole('button')
		.click();

	await expect(page.getByTestId('clear-cache-tmdb')).toHaveCount(0);
	await expect(page.getByTestId('clear-cache-all')).toHaveCount(0);
});

test('an administrator turns a source on with its switch, keeps it and resets it', async ({
	page
}) => {
	await page.goto('/settings/server?section=enrichment_open_library');
	const card = page.getByRole('group', { name: 'Open Library', exact: true });
	const toggle = card.getByRole('switch', { name: 'Turned on', exact: true });
	await expect(toggle).toHaveAttribute('aria-checked', 'false');

	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-checked', 'true');
	await card.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(card.getByRole('alert')).toHaveCount(0);

	await page.reload();
	await expect(toggle).toHaveAttribute('aria-checked', 'true');

	await card.getByRole('button', { name: 'Reset to default' }).click();
	// The header's own badge is the first; the settings below it have theirs after.
	await expect(card.getByText('Default', { exact: true }).first()).toBeVisible();
	await expect(toggle).toHaveAttribute('aria-checked', 'false');
});

test('the history lists what was saved and reset, newest first', async ({ page, request }) => {
	await request.patch('/api/v1/settings/instance', { data: { values: { 'backup.keep_last': 4 } } });
	await request.patch('/api/v1/settings/instance', { data: { values: { 'backup.keep_last': 6 } } });
	await request.delete('/api/v1/settings/instance/backup.keep_last');

	await page.goto('/settings/server');
	const card = page.getByTestId('settings-history');
	await card.scrollIntoViewIfNeeded();
	await card.getByRole('button', { name: 'Show' }).click();

	const entries = card.getByRole('listitem');
	await expect(entries.first()).toContainText('Back to the default');
	await expect(entries.first()).toContainText('Backups to keep');
	await expect(entries.nth(1)).toContainText('Changed');
	await expect(entries.nth(1)).toContainText('4');
	await expect(entries.nth(1)).toContainText('6');
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/desktop-settings-history.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/phone-settings-history.png` });
	}
});

test('a size is set as an amount and a unit, kept across a reload and reset', async ({ page }) => {
	await page.goto('/settings/server');
	const card = page.getByRole('listitem').filter({
		has: page.getByRole('heading', { name: 'Low backup space warning', exact: true })
	});
	await expect(card.getByText('Default', { exact: true })).toBeVisible();
	await expect(page.getByLabel('Low backup space warning amount')).toHaveValue('1');
	await expect(page.getByLabel('Low backup space warning unit')).toHaveValue('GiB');

	await page.getByLabel('Low backup space warning amount').fill('512');
	await page.getByLabel('Low backup space warning unit').selectOption('MiB');
	await card.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/desktop-size-setting.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/phone-size-setting.png` });
		await page.setViewportSize({ width: 1280, height: 800 });
	}

	await page.reload();
	await expect(page.getByLabel('Low backup space warning amount')).toHaveValue('512');
	await expect(page.getByLabel('Low backup space warning unit')).toHaveValue('MiB');

	await card.getByRole('button', { name: 'Reset to default' }).click();
	await expect(page.getByLabel('Low backup space warning amount')).toHaveValue('1');
	await expect(page.getByLabel('Low backup space warning unit')).toHaveValue('GiB');
});

test('a time is set as an amount and a unit, kept across a reload and reset', async ({ page }) => {
	await page.goto('/settings/server');
	const card = page.getByRole('listitem').filter({
		has: page.getByRole('heading', { name: 'Data export lifetime', exact: true })
	});
	await expect(page.getByLabel('Data export lifetime amount')).toHaveValue('24');
	await expect(page.getByLabel('Data export lifetime unit')).toHaveValue('h');

	await page.getByLabel('Data export lifetime amount').fill('2');
	await page.getByLabel('Data export lifetime unit').selectOption('days');
	await card.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/desktop-time-setting.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await card.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/phone-time-setting.png` });
		await page.setViewportSize({ width: 1280, height: 800 });
	}

	await page.reload();
	await expect(page.getByLabel('Data export lifetime amount')).toHaveValue('2');
	await expect(page.getByLabel('Data export lifetime unit')).toHaveValue('days');

	// Under the floor of an hour the server refuses it, and says so.
	await page.getByLabel('Data export lifetime amount').fill('30');
	await page.getByLabel('Data export lifetime unit').selectOption('min');
	await card.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText(/between 1 h and 3650 days/)).toBeVisible();

	await card.getByRole('button', { name: 'Reset to default' }).click();
	await expect(page.getByLabel('Data export lifetime amount')).toHaveValue('24');
	await expect(page.getByLabel('Data export lifetime unit')).toHaveValue('h');
});
