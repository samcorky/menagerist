import { test, expect } from './fixtures';
import { openQuickCapture, uniqueName } from './helpers';

/**
 * Quick capture reads the item types once a code is scanned. When that fails the sheet says so,
 * instead of looking as if the type had no capture fields, and the name still saves.
 */
test('says the type fields could not be loaded, and still saves the name', async ({
	page
}, testInfo) => {
	await page.addInitScript(() => {
		navigator.mediaDevices.getUserMedia = () =>
			Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
	});
	await page.route(/\/api\/v1\/node-types(\?|$)/, (route) => route.abort());
	const name = uniqueName('No types');

	await page.goto('/');
	const capture = await openQuickCapture(page);
	await capture.getByRole('button', { name: 'Scan barcode' }).click();
	const scanner = page.getByRole('dialog', { name: 'Scan barcode' });
	await scanner.getByLabel('Or type the code').fill('4006381333931');
	await scanner.getByRole('button', { name: 'Use code' }).click();
	await expect(scanner).toBeHidden();

	await expect(capture.getByText('The item types could not be loaded')).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots)
		await capture.screenshot({ path: `${shots}/capture-types-${testInfo.project.name}.png` });

	// Another try asks again; with the types still unavailable the notice stays.
	await capture.getByRole('button', { name: 'Try again' }).click();
	await expect(capture.getByText('The item types could not be loaded')).toBeVisible();

	await capture.getByPlaceholder('Name…').fill(name);
	await capture.getByRole('button', { name: /^Saving…$|^Save$/ }).click();
	await expect(capture).toBeHidden();
});
