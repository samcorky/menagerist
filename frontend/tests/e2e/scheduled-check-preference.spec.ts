import { test, expect } from './fixtures';

test.afterEach(async ({ request }) => {
	// The e2e account is shared: leave its preferences as they were found.
	await request.delete('/api/v1/me/settings/enrichment.scheduled_check');
});

test('a person can leave the scheduled check of their linked items', async ({ page }) => {
	await page.goto('/settings/preferences?section=enrichment');
	const check = page.getByLabel('Check my linked items');
	await expect(check).toBeChecked();
	await page.waitForLoadState('networkidle');
	const dir = process.env.SHOTS_DIR;
	if (dir) await check.scrollIntoViewIfNeeded();
	if (dir) await page.screenshot({ path: `${dir}/scheduled-check-desktop.png` });

	await check.click();
	await expect(check).not.toBeChecked();
	await page.reload();
	await expect(page.getByLabel('Check my linked items')).not.toBeChecked();

	await page.setViewportSize({ width: 390, height: 844 });
	await page.getByLabel('Check my linked items').scrollIntoViewIfNeeded();
	if (dir) await page.screenshot({ path: `${dir}/scheduled-check-phone.png` });
});
