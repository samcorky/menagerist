import { test, expect } from './fixtures';
import { createItemType, uniqueName, chooseItemType } from './helpers';

/**
 * Input, validation and view coverage for the date, partial date and duration field kinds, driven
 * through the real UI. Split from field-types.spec.ts so the end-to-end shards stay balanced.
 */

test('date field: input via the calendar and view', async ({ page }) => {
	const typeLabel = uniqueName('Film');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Released', kind: 'date' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Alien'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Released' }).click();
	const now = new Date();
	const iso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-15`;
	await page.locator(`[data-calendar-cell][data-value="${iso}"]`).click();

	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Released')).toBeVisible();
	await page.reload();
	await expect(page.getByText('Released')).toBeVisible();
});

test('partial date field: placeholder, live preview, and view at the precision entered', async ({
	page
}) => {
	const typeLabel = uniqueName('Record');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Pressed', kind: 'partialdate' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Blue'));
	await chooseItemType(page, typeLabel);

	const input = page.getByLabel('Pressed');
	await expect(input).toHaveAttribute('placeholder', 'YYYY, YYYY-MM or YYYY-MM-DD');
	await input.fill('1973-03');
	await expect(page.getByText('March 1973', { exact: true })).toBeVisible();

	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('March 1973', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('March 1973', { exact: true })).toBeVisible();
});

test('partial date field: a year alone is kept as a year, and a bad value shows an error', async ({
	page
}) => {
	const typeLabel = uniqueName('Record');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Pressed', kind: 'partialdate' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Rumours'));
	await chooseItemType(page, typeLabel);

	const input = page.getByLabel('Pressed');
	await input.fill('1973-13');
	// Client errors only surface once the field has been left.
	await page.getByLabel('Name').click();
	await expect(page.locator('p.text-destructive')).toContainText('1973-03-14');

	await input.fill('1977');
	await page.getByLabel('Name').click();
	await expect(page.locator('p.text-destructive')).toHaveCount(0);

	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);
	await expect(page.getByText('1977', { exact: true })).toBeVisible();
});

test('duration field: m:ss entry, tidied on blur, and shown as a clock', async ({ page }) => {
	const typeLabel = uniqueName('Album');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Running time', kind: 'duration' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Abbey Road'));
	await chooseItemType(page, typeLabel);

	const input = page.getByLabel('Running time');
	await input.fill('1h 2m 3s');
	await page.getByLabel('Name').click();
	await expect(input).toHaveValue('1:02:03');

	await input.fill('225');
	await page.getByLabel('Name').click();
	await expect(input).toHaveValue('3:45');

	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('3:45', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('3:45', { exact: true })).toBeVisible();
});

test('duration field: unreadable text shows an error and the save is rejected until it is fixed', async ({
	page
}) => {
	const typeLabel = uniqueName('Album');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Running time', kind: 'duration' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Revolver'));
	await chooseItemType(page, typeLabel);

	const input = page.getByLabel('Running time');
	await input.fill('about three minutes');
	await page.getByLabel('Name').click();
	await expect(page.locator('p.text-destructive')).toContainText('3:45');

	// The server rejects the value; its error stays until the next save.
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page).toHaveURL(/\/items\/new$/);

	await input.fill('3:45');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);
	await expect(page.getByText('3:45', { exact: true })).toBeVisible();
});
