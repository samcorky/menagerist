import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A quantity field's units can be saved as a list and used on another field (#1684). */

test.afterEach(async ({ request }) => {
	const mine = await request.get('/api/v1/presets?kind=unit_list&limit=100');
	const saved = (await mine.json()) as { id: string; label: string }[];
	for (const preset of saved.filter((p) => p.label.startsWith('Pantry units'))) {
		await request.delete(`/api/v1/presets/${preset.id}`);
	}
});

test('units saved as a list are used on another field and shown in the library', async ({
	page
}) => {
	const listName = uniqueName('Pantry units');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(uniqueName('Pantry'));
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Weight');
	await form.getByLabel('Field type').last().selectOption('quantity');
	await form.getByLabel('Units', { exact: true }).selectOption({ label: 'Mass' });
	await form.getByRole('button', { name: 'Remove oz' }).click();

	await form.getByRole('button', { name: 'Save these units as a list' }).click();
	await page.getByRole('dialog').getByLabel('Label', { exact: true }).fill(listName);
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page.getByText('Saved for reuse')).toBeVisible();

	// A second field starts empty and takes the saved list.
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Other weight');
	await form.getByLabel('Field type').last().selectOption('quantity');
	await form.getByRole('button', { name: 'Use a saved list' }).last().click();
	await page
		.getByRole('listitem')
		.filter({ hasText: listName })
		.getByRole('button', { name: 'Add', exact: true })
		.click();
	await expect(form.getByLabel('Remove kg')).toHaveCount(2);
	await expect(form.getByLabel('Remove oz')).toHaveCount(0);

	await page.goto('/library/saved-fields');
	await expect(page.getByText(listName)).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.getByText(listName).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/library-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.getByText(listName).scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/library-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});
