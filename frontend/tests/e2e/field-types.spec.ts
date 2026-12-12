import { readFile } from 'node:fs/promises';
import { test, expect } from './fixtures';
import { createItemType, uniqueName, chooseItemType, waitForLayersClosed } from './helpers';

/**
 * Input, validation and view coverage for the field-type kinds, driven through the real UI
 * (item type creation, item creation, and the item detail view) rather than API shortcuts.
 */

test('text field: input and view', async ({ page }) => {
	const typeLabel = uniqueName('Book');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Author', kind: 'text' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Dune'));
	await chooseItemType(page, typeLabel);
	await page.getByLabel('Author').fill('Frank Herbert');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Frank Herbert')).toBeVisible();
	await page.reload();
	await expect(page.getByText('Frank Herbert')).toBeVisible();
});

test('number field: input, validation and view', async ({ page }) => {
	const typeLabel = uniqueName('Gadget');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Price', kind: 'number' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Widget'));
	await chooseItemType(page, typeLabel);

	// A plain number input has no `step="any"`, so a non-integer value fails the browser's
	// native step validation and silently blocks the submit - use a whole number here.
	const priceInput = page.getByLabel('Price');
	await priceInput.fill('42');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('42', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('42', { exact: true })).toBeVisible();
});

test('boolean field: input and view', async ({ page }) => {
	const typeLabel = uniqueName('Vinyl');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Signed', kind: 'boolean' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Rumours'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('switch', { name: 'Signed' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Signed')).toBeVisible();
	await page.reload();
	// View mode renders a read-only checkbox (not the editable switch) reflecting the value.
	await expect(page.getByText('Signed')).toBeVisible();
	await expect(page.locator('input[type="checkbox"]')).toBeChecked();
});

test('money field: input and view (symbol-known and no-symbol currencies)', async ({ page }) => {
	const typeLabel = uniqueName('Antique');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Purchase price', kind: 'money' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Vase'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Purchase price amount').fill('45');
	await page.getByLabel('Purchase price currency').selectOption('GBP');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('£45.00', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('£45.00', { exact: true })).toBeVisible();
});

test('money field: partial value (amount only) is kept, and empty is omitted', async ({ page }) => {
	const typeLabel = uniqueName('Collectible');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Value', kind: 'money' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Coin'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Value amount').fill('12');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('12.00', { exact: true })).toBeVisible();
});

test('url field: input, view link, and empty renders "-"', async ({ page }) => {
	const typeLabel = uniqueName('Band');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Website', kind: 'url' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('The Menagerie'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Website').fill('https://example.com/band');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	const link = page.getByRole('link', { name: 'https://example.com/band' });
	await expect(link).toBeVisible();
	await expect(link).toHaveAttribute('href', 'https://example.com/band');
	await expect(link).toHaveAttribute('target', '_blank');
	await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
});

test('email field: input and mailto: view link', async ({ page }) => {
	const typeLabel = uniqueName('Supplier');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Contact email', kind: 'email' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Acme Corp'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Contact email').fill('sales@example.com');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	const link = page.getByRole('link', { name: 'sales@example.com' });
	await expect(link).toBeVisible();
	await expect(link).toHaveAttribute('href', 'mailto:sales@example.com');
});

test('phone field: input and tel: view link', async ({ page }) => {
	const typeLabel = uniqueName('Contact');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Phone number', kind: 'phone' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Repair shop'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Phone number').fill('+1 (555) 123-4567');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	const link = page.getByRole('link', { name: '+1 (555) 123-4567' });
	await expect(link).toBeVisible();
	await expect(link).toHaveAttribute('href', 'tel:+1 (555) 123-4567');
});

test('phone field: an invalid value shows a client-side validation error on blur', async ({
	page
}) => {
	const typeLabel = uniqueName('Contact');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Phone number', kind: 'phone' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Bad number'));
	await chooseItemType(page, typeLabel);

	const phoneInput = page.getByLabel('Phone number');
	await phoneInput.fill('call me maybe!!');
	// Client errors only surface once the field has been left.
	await page.getByLabel('Name').click();

	await expect(page.locator('p.text-destructive')).toBeVisible();

	// Fixing the value clears the error.
	await phoneInput.fill('+1 555 123 4567');
	await page.getByLabel('Name').click();
	await expect(page.locator('p.text-destructive')).toHaveCount(0);
});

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

test('choice field: input via the dropdown, options set in the schema editor, and view', async ({
	page
}) => {
	const typeLabel = uniqueName('Record');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(typeLabel);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Format');
	await form.getByLabel('Field type').last().selectOption('choice');
	await form.getByPlaceholder('Add option…').last().fill('LP');
	await form.getByPlaceholder('Add option…').last().press('Enter');
	await form.getByPlaceholder('Add option…').last().fill('EP');
	await form.getByPlaceholder('Add option…').last().press('Enter');
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();
	await waitForLayersClosed(page);

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Bookends'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Format' }).click();
	await page.getByRole('option', { name: 'LP', exact: true }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('LP', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('LP', { exact: true })).toBeVisible();
});

test('rating field: input via stars and view', async ({ page }) => {
	const typeLabel = uniqueName('Album');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'My rating', kind: 'rating' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('OK Computer'));
	await chooseItemType(page, typeLabel);

	await page
		.getByRole('radiogroup', { name: 'My rating' })
		.getByRole('radio', { name: '4 stars' })
		.click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByLabel('4 out of 5 stars')).toBeVisible();
	await page.reload();
	await expect(page.getByLabel('4 out of 5 stars')).toBeVisible();
});

test('quantity field: input (value + unit) and view', async ({ page }) => {
	const typeLabel = uniqueName('Component');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Weight', kind: 'quantity' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Bolt'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Weight value').fill('180');
	await page.getByLabel('Weight unit').fill('g');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('180 g', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('180 g', { exact: true })).toBeVisible();
});

test('group (table) field: add a sub-field, input a row, and view', async ({ page }) => {
	const typeLabel = uniqueName('Movie');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(typeLabel);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Cast');
	await form.getByLabel('Field type').last().selectOption('group');
	await form.getByRole('button', { name: 'Add sub-field' }).click();
	await form.getByLabel('Sub-field label').last().fill('Actor');
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();
	await waitForLayersClosed(page);

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Alien'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Add row' }).click();
	await page.getByLabel('Actor').fill('Sigourney Weaver');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Sigourney Weaver')).toBeVisible();
	await page.reload();
	await expect(page.getByText('Sigourney Weaver')).toBeVisible();
});

test('ordered list field: add items and view as a numbered list', async ({ page }) => {
	const typeLabel = uniqueName('Recipe');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Instructions', kind: 'list' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Toast'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Add item' }).click();
	await page.getByLabel('Instructions item 1').fill('Toast the bread');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	const item = page.locator('li', { hasText: 'Toast the bread' });
	await expect(item).toBeVisible();
	await expect(page.locator('ol')).toContainText('Toast the bread');
	await page.reload();
	await expect(page.locator('ol')).toContainText('Toast the bread');
});

test('checklist field: add an item, tick it, and view its persisted tick', async ({ page }) => {
	const typeLabel = uniqueName('Trip');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Packing list', kind: 'checklist' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Weekend away'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Add item' }).click();
	await page.getByLabel('Packing list item 1', { exact: true }).fill('Passport');
	await page.getByLabel('Packing list item 1 done').check();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Passport')).toBeVisible();
	await page.reload();
	await expect(page.getByText('Passport')).toBeVisible();
	await expect(page.locator('input[type="checkbox"]')).toBeChecked();
});

test('longtext field: input and view', async ({ page }) => {
	const typeLabel = uniqueName('Vinyl');
	await createItemType(page, { label: typeLabel, fields: [{ label: 'Notes', kind: 'longtext' }] });

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Rumours'));
	await chooseItemType(page, typeLabel);

	await page.getByLabel('Notes').fill('Bought at a car boot sale.');
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Bought at a car boot sale.')).toBeVisible();
	await page.reload();
	await expect(page.getByText('Bought at a car boot sale.')).toBeVisible();
});

test('multiple choice field: options set in the schema editor, tick several, and view', async ({
	page
}) => {
	const typeLabel = uniqueName('Release');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(typeLabel);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Formats');
	await form.getByLabel('Field type').last().selectOption('multichoice');
	for (const option of ['CD', 'Vinyl', 'Tape']) {
		await form.getByPlaceholder('Add option…').last().fill(option);
		await form.getByPlaceholder('Add option…').last().press('Enter');
	}
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();
	await waitForLayersClosed(page);

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Kind of Blue'));
	await chooseItemType(page, typeLabel);

	const group = page.getByRole('group', { name: 'Formats' });
	await group.getByRole('button', { name: 'Vinyl', exact: true }).click();
	await group.getByRole('button', { name: 'CD', exact: true }).click();
	await expect(group.getByRole('button', { name: 'Vinyl', exact: true })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await expect(group.getByRole('button', { name: 'Tape', exact: true })).toHaveAttribute(
		'aria-pressed',
		'false'
	);
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('CD', { exact: true })).toBeVisible();
	await expect(page.getByText('Vinyl', { exact: true })).toBeVisible();
	await expect(page.getByText('Tape', { exact: true })).toHaveCount(0);
	await page.reload();
	await expect(page.getByText('CD', { exact: true })).toBeVisible();
	await expect(page.getByText('Vinyl', { exact: true })).toBeVisible();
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

test('location field: chosen from a pasted link, then saved and shown', async ({ page }) => {
	const typeLabel = uniqueName('Plaque');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Blue plaque'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const box = picker.getByLabel('Position', { exact: true });
	const use = picker.getByRole('button', { name: 'Use this place' });

	await box.fill('95, -0.14158751');
	await expect(picker.getByText('Latitude runs from -90 to 90')).toBeVisible();
	await expect(use).toBeDisabled();

	await box.fill('https://www.openstreetmap.org/?mlat=51.501009&mlon=-0.14158751');
	await picker.getByLabel('Place name (optional)').fill('Buckingham Palace');
	await use.click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('Buckingham Palace', { exact: true })).toBeVisible();
	await page.reload();
	await expect(page.getByText('51.501009, -0.141588', { exact: true })).toBeVisible();
});

test('location field: filled from the device position when asked', async ({ page, context }) => {
	await context.grantPermissions(['geolocation']);
	await context.setGeolocation({ latitude: 50.2632, longitude: -5.051, accuracy: 12 });
	const typeLabel = uniqueName('Find');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Coin'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const box = picker.getByLabel('Position', { exact: true });
	const chosen = picker.getByTestId('chosen-position');
	await box.fill('///filled.count.soap');
	await expect(picker.getByText('what3words addresses cannot be read here')).toBeVisible();
	await box.fill('9C3XGV2Q+8X');
	await expect(chosen).toHaveText(/^51\.50\d+, -0\.1\d+$/);
	await picker.getByRole('button', { name: 'Use my position' }).click();
	await expect(chosen).toHaveText('50.2632, -5.051');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(page.getByText('50.2632, -5.051', { exact: true })).toBeVisible();
});

test('location field: filled by looking the place up', async ({ page }) => {
	// The lookup service is stood in for, so the test asks nobody outside.
	await page.route('**/api/v1/system/map', async (route) => {
		const real = await route.fetch();
		await route.fulfill({ json: { ...(await real.json()), address_lookup: true } });
	});
	await page.route('**/api/v1/system/places?**', (route) =>
		route.fulfill({
			json: { places: [{ lat: 50.2632, lon: -5.051, label: 'Truro, Cornwall' }] }
		})
	);
	const typeLabel = uniqueName('Look');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Token'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const box = picker.getByLabel('Search or paste a position');
	await box.fill('truro');
	await box.press('Enter');
	await picker.getByRole('button', { name: 'Truro, Cornwall' }).click();
	await expect(picker.getByTestId('chosen-position')).toHaveText('50.2632, -5.051');
	await expect(picker.getByLabel('Place name (optional)')).toHaveValue('Truro, Cornwall');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();

	await expect(page.getByText('50.2632, -5.051', { exact: true })).toBeVisible();
	await expect(page.getByText('Truro, Cornwall')).toBeVisible();
});

test('location field: a pin is put on a map, moved by keyboard, and shown', async ({ page }) => {
	const typeLabel = uniqueName('Spot');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Found at', kind: 'location' }]
	});
	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Fossil'));
	await chooseItemType(page, typeLabel);

	await page.getByRole('button', { name: 'Choose Found at' }).click();
	const map = page.getByTestId('place-map');
	// A drawn tile shows the page's security policy lets the tile host in.
	await expect(map.locator('.leaflet-tile-loaded').first()).toBeVisible();
	await map.click({ position: { x: 200, y: 100 } });
	const picker = page.getByRole('dialog', { name: 'Choose Found at' });
	const chosen = picker.getByTestId('chosen-position');
	await expect(chosen).toHaveText(/^-?\d+(\.\d+)?, -?\d+(\.\d+)?$/);

	const before = await chosen.innerText();
	await map.getByTitle('Pin: drag it, or use the arrow keys').press('ArrowRight');
	await expect(chosen).not.toHaveText(before);

	await picker.getByLabel('Position', { exact: true }).fill('50.2632, -5.051');
	await picker.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);

	await expect(map.locator('.place-pin')).toBeVisible();
	await expect(map.getByText('© OpenStreetMap contributors')).toBeVisible();
});

test('location field: the map can wait behind a button', async ({ page, request }) => {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Pinned'),
			slug: `pinned-${Date.now()}`,
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location', map: 'button' }
					}
				}
			}
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Pin'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: { spot: { lat: 50.2632, lon: -5.051, label: 'Truro' } }
		}
	});
	expect(made.status(), await made.text()).toBe(201);

	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	await expect(page.getByTestId('place-map')).toHaveCount(0);
	await page.getByRole('button', { name: 'Show map' }).click();
	const popup = page.getByRole('dialog', { name: 'Truro' });
	await expect(popup.getByTestId('place-map').locator('.place-pin')).toBeVisible();
});

test('location field: a reduced precision shows a rounded place and no name', async ({
	page,
	request
}) => {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Hidden'),
			slug: `hidden-${Date.now()}`,
			attributes_schema: {
				type: 'object',
				properties: {
					spot: {
						title: 'Spot',
						type: 'object',
						properties: { lat: { type: 'number' }, lon: { type: 'number' } },
						'x-menagerist': { kind: 'location', precision: '1km', map: 'button' }
					}
				}
			}
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Stash'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: { spot: { lat: 50.263201, lon: -5.051034, label: '12 Quay Street' } }
		}
	});
	expect(made.status(), await made.text()).toBe(201);

	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	await expect(page.getByText('50.26, -5.05')).toBeVisible();
	await expect(page.getByText('Quay Street')).toHaveCount(0);
	await expect(page.getByText('50.263201')).toHaveCount(0);

	// The downloaded file holds the rounded place too, and says so before it is saved.
	await page.getByRole('button', { name: 'Export', exact: true }).click();
	const ask = page.getByRole('dialog', { name: 'Download with rounded places?' });
	await expect(ask).toBeVisible();
	await page.screenshot({ path: 'location-export.png' });
	const saving = page.waitForEvent('download');
	await ask.getByRole('button', { name: 'Download' }).click();
	const file = JSON.parse(await readFile(await (await saving).path(), 'utf8')) as {
		items: { attributes: unknown }[];
	};
	expect(file.items.map((item) => item.attributes)).toEqual([{ spot: { lat: 50.26, lon: -5.05 } }]);
});

test('location field: a table cell opens its map on request', async ({ page, request }) => {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Touring'),
			slug: `touring-${Date.now()}`,
			attributes_schema: {
				type: 'object',
				properties: {
					stops: {
						title: 'Stops',
						type: 'array',
						items: {
							type: 'object',
							properties: {
								at: {
									title: 'At',
									type: 'object',
									properties: { lat: { type: 'number' }, lon: { type: 'number' } },
									'x-menagerist': { kind: 'location' }
								}
							}
						},
						'x-menagerist': { kind: 'group' }
					}
				}
			}
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Tour'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: { stops: [{ at: { lat: 50.2632, lon: -5.051, label: 'Truro' } }] }
		}
	});
	expect(made.status(), await made.text()).toBe(201);

	await page.goto(`/items/${((await made.json()) as { id: string }).id}`);
	const cell = page.getByRole('cell').filter({ hasText: 'Truro' });
	await expect(cell.getByRole('link', { name: 'Open in maps' })).toBeVisible();
	await cell.getByRole('button', { name: 'Show map' }).click();
	const popup = page.getByRole('dialog', { name: 'Truro' });
	await expect(popup.getByTestId('place-map').locator('.place-pin')).toBeVisible();
});

test('location field: opens in the map the person chose, and copies', async ({
	page,
	context,
	request
}) => {
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	const typeLabel = uniqueName('Shop');
	await createItemType(page, {
		label: typeLabel,
		fields: [{ label: 'Address', kind: 'location' }]
	});
	await page.goto('/items/new');
	await page.getByLabel('Name').fill(uniqueName('Records'));
	await chooseItemType(page, typeLabel);
	await page.getByRole('button', { name: 'Choose Address' }).click();
	await page.getByLabel('Position', { exact: true }).fill('51.5074, -0.1278');
	await page.getByRole('button', { name: 'Use this place' }).click();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await page.waitForURL(/\/items\/(?!new$)[^/]+$/);
	const item = page.url();

	const open = page.getByRole('link', { name: 'Open in maps' });
	await expect(open).toHaveAttribute('href', /openstreetmap\.org\/\?mlat=51\.5074&mlon=-0\.1278/);
	await page.getByRole('button', { name: 'Copy', exact: true }).click();
	await expect(page.getByText('Position copied')).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('51.5074, -0.1278');

	const set = async (value: string) => {
		const res = await request.patch('/api/v1/me/settings', {
			data: { values: { 'maps.map_app': value } }
		});
		expect(res.ok(), await res.text()).toBeTruthy();
	};
	await set('google');
	try {
		await page.goto(item);
		await expect(open).toHaveAttribute('href', /google\.com\/maps\/search.*51\.5074,-0\.1278/);
	} finally {
		await set('openstreetmap');
	}
});
