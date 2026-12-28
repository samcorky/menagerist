import { test, expect } from './fixtures';

test.afterEach(async ({ request }) => {
	// The e2e account is shared: leave its preferences as they were found.
	await request.delete('/api/v1/me/settings/enrichment.scheduled_check');
	await request.delete('/api/v1/me/settings/enrichment.scheduled_fill');
});

test('a person can leave the scheduled check of their items', async ({ page }) => {
	await page.goto('/settings/preferences?section=enrichment');
	const check = page.getByLabel('Check my items');
	await expect(check).toBeChecked();
	await page.waitForLoadState('networkidle');
	const dir = process.env.SHOTS_DIR;
	if (dir) await check.scrollIntoViewIfNeeded();
	if (dir) await page.screenshot({ path: `${dir}/scheduled-check-desktop.png` });

	await check.click();
	await expect(check).not.toBeChecked();
	await page.reload();
	await expect(page.getByLabel('Check my items')).not.toBeChecked();

	await page.setViewportSize({ width: 390, height: 844 });
	await page.getByLabel('Check my items').scrollIntoViewIfNeeded();
	if (dir) await page.screenshot({ path: `${dir}/scheduled-check-phone.png` });
});

test('a person can have the scheduled check fill in empty fields by itself (#1791)', async ({
	page
}) => {
	await page.goto('/settings/preferences?section=enrichment');
	const fill = page.getByLabel('Fill in empty fields on the scheduled check');
	// Off until they ask for it.
	await expect(fill).not.toBeChecked();
	await page.waitForLoadState('networkidle');
	const dir = process.env.SHOTS_DIR;
	await fill.click();
	await expect(fill).toBeChecked();
	if (dir) await fill.scrollIntoViewIfNeeded();
	await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
	if (dir) await page.screenshot({ path: `${dir}/scheduled-fill-desktop.png` });
	await page.reload();
	await expect(page.getByLabel('Fill in empty fields on the scheduled check')).toBeChecked();

	await page.setViewportSize({ width: 390, height: 844 });
	await page.getByLabel('Fill in empty fields on the scheduled check').scrollIntoViewIfNeeded();
	if (dir) await page.screenshot({ path: `${dir}/scheduled-fill-phone.png` });
});
