import { test, expect } from './fixtures';
import { openQuickCapture, uniqueName } from './helpers';

/**
 * A dialog keeps its title and its actions in view while a long body scrolls (#1333). A phone held
 * sideways is short enough that a form taller than the screen shows it.
 */
test('Edit list keeps its title and Save in view on a short screen', async ({ page, request }) => {
	const label = uniqueName('Grades');
	const res = await request.post('/api/v1/presets', {
		data: {
			kind: 'choice_list',
			label,
			definition: { options: Array.from({ length: 40 }, (_, i) => `Grade ${i + 1}`) }
		}
	});
	expect(res.status(), await res.text()).toBe(201);
	const id = ((await res.json()) as { id: string }).id;

	try {
		await page.setViewportSize({ width: 667, height: 340 });
		await page.goto('/library/saved-fields');
		await page.getByRole('button', { name: `Edit ${label}` }).click();
		const dialog = page.getByRole('dialog', { name: 'Edit list' });
		await expect(dialog).toBeVisible();

		await expect(dialog.getByRole('heading', { name: 'Edit list' })).toBeInViewport();
		await expect(dialog.getByRole('button', { name: 'Save' })).toBeInViewport();
		await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeInViewport();
		// What is long scrolls inside the dialog, not the dialog itself.
		const body = dialog.locator('[data-slot="responsive-dialog-body"]');
		expect(await body.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/dialog-pinned-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
		await expect(dialog.getByRole('button', { name: 'Save' })).toBeInViewport();
		if (shots) await page.screenshot({ path: `${shots}/dialog-pinned-desktop.png` });
	} finally {
		await request.delete(`/api/v1/presets/${id}`);
	}
});

test('New smart collection keeps its Create button in view on a short screen', async ({ page }) => {
	await page.setViewportSize({ width: 667, height: 340 });
	await page.goto('/collections');
	await page.getByRole('button', { name: 'New collection' }).first().click();
	const dialog = page.getByRole('dialog', { name: 'New collection' });
	await expect(dialog).toBeVisible();
	await dialog.getByRole('radio', { name: /Smart/ }).check();

	await expect(dialog.getByRole('heading', { name: 'New collection' })).toBeInViewport();
	await expect(dialog.getByRole('button', { name: 'Create collection' })).toBeInViewport();
	await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeInViewport();
	const body = dialog.locator('[data-slot="responsive-dialog-body"]');
	expect(await body.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/dialog-smart-phone.png` });
});

test('Quick capture keeps its Save in view on a short screen', async ({ page }) => {
	await page.setViewportSize({ width: 667, height: 300 });
	await page.goto('/');
	const dialog = await openQuickCapture(page);

	await expect(dialog.getByRole('heading', { name: 'Quick capture' })).toBeInViewport();
	await expect(dialog.getByRole('button', { name: 'Save' })).toBeInViewport();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/dialog-capture-phone.png` });
});
