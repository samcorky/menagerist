import { expect, test } from './fixtures';

/** The curl snippet in Swagger's Try it out asks for JSON where the route answers JSON (#1634). */
test('the curl snippet for a JSON route asks for application/json', async ({ page }) => {
	await page.goto('/api/docs#/Nodes/list_nodes');
	const operation = page.locator('#operations-Nodes-list_nodes');
	await expect(operation).toBeVisible();
	if (!(await operation.evaluate((el) => el.classList.contains('is-open')))) {
		await operation.locator('.opblock-summary-control').click();
	}
	// The docs page opens every operation ready to try.
	await operation.getByRole('button', { name: 'Execute' }).click();

	const curl = operation.locator('.curl-command .microlight').first();
	await expect(curl).toContainText('accept: application/json');
	await expect(curl).not.toContainText('accept: */*');
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await curl.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/desktop-swagger-accept.png` });
		await page.setViewportSize({ width: 360, height: 740 });
		await curl.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/phone-swagger-accept.png` });
	}
});
