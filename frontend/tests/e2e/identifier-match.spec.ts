import { test, expect } from './fixtures';
import { chooseItemType, ownedData, uniqueName, waitForLayersClosed } from './helpers';

/**
 * A field that takes barcodes is offered as the one that identifies the item, and once a type has
 * one, adding an item with the same value warns without blocking (#1605).
 */
const { trackItemFromUrl, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

test('a barcode field is offered as the identifier, and a repeated code warns', async ({
	page
}) => {
	const label = uniqueName('Record');
	const code = `CAT-${Date.now()}`;

	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(label);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Catalogue number');
	await expect(form.getByText('takes barcodes')).toHaveCount(0);
	await form.getByRole('button', { name: 'More field actions' }).last().click();
	await page.getByRole('menuitemcheckbox', { name: 'Takes barcodes' }).click();
	await page.keyboard.press('Escape');

	await expect(page.getByRole('menu')).toBeHidden();
	const offer = form.getByRole('button', { name: 'Use it to spot duplicates' });
	await expect(offer).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/identifier-offer-desktop.png` });
	await offer.click();
	await expect(offer).toHaveCount(0);
	await expect(form.getByText('Identifies', { exact: true })).toBeVisible();
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();
	await waitForLayersClosed(page);

	// The first item holds the code.
	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('First pressing'));
	await chooseItemType(page, label);
	await page.getByRole('textbox', { name: 'Catalogue number' }).fill(code);
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);
	trackItemFromUrl(page);

	// A second one with the same code is warned of; a different code is not.
	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Second pressing'));
	await chooseItemType(page, label);
	const field = page.getByRole('textbox', { name: 'Catalogue number' });
	await field.fill('something else');
	await expect(page.getByText('You may already own this')).toHaveCount(0);
	await field.fill(code);
	const warning = page.getByText(`with the same Catalogue number (“${code}”)`);
	await expect(warning).toBeVisible();
	await expect(page.getByRole('link', { name: 'Open it' })).toBeVisible();
	if (shots) {
		await page.screenshot({ path: `${shots}/identifier-warning-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/identifier-warning-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// It never blocks the save.
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);
	trackItemFromUrl(page);
});
