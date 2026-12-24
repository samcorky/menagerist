import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A file says when and by which version it was made, and warns when that is newer (#1662). */
test('the import preview says where a file came from and warns about a newer version', async ({
	page
}) => {
	const label = uniqueName('Grades');
	const file = {
		format: 'menagerist-bundle',
		version: 3,
		exported_at: '2026-12-23T09:30:00+00:00',
		app_version: '9999.1.0',
		presets: [
			{
				ref: 'grades',
				kind: 'choice_list',
				label,
				definition: { options: ['Mint', 'Good'] }
			}
		]
	};

	await page.goto('/library/saved-fields');
	await page
		.locator('input[type="file"]')
		.first()
		.setInputFiles({
			name: 'grades.json',
			mimeType: 'application/json',
			buffer: Buffer.from(JSON.stringify(file))
		});

	const dialog = page.getByRole('dialog');
	await expect(
		dialog.getByText(/^This file was made .*2026.* by Menagerist 9999\.1\.0\.$/)
	).toBeVisible();
	await expect(dialog.getByRole('status')).toContainText('newer version of Menagerist');

	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/desktop-bundle-made-at.png` });
	await page.setViewportSize({ width: 390, height: 800 });
	if (shots) await page.screenshot({ path: `${shots}/phone-bundle-made-at.png` });
	await page.setViewportSize({ width: 1280, height: 720 });
});
