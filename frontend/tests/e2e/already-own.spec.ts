import { test, expect } from './fixtures';
import { chooseItemType, openQuickCapture, ownedData, uniqueName } from './helpers';

/**
 * Adding an item says so when you already have one of that type with the same name. It warns and
 * never blocks, and it looks only within the chosen type.
 */
const { makeItemType, makeItem, trackItemFromUrl, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

test('the New item form warns of a namesake of the chosen type, and still saves', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Gadget'));
	const other = await makeItemType(request, uniqueName('Widget'));
	const name = uniqueName('Namesake');
	const existing = await makeItem(request, name, type.slug);

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(name);
	await expect(page.getByText('You may already own this')).toHaveCount(0);

	// Another type with the same name is not a duplicate.
	await chooseItemType(page, other.label);
	await expect(page.getByText('You may already own this')).toHaveCount(0);

	await chooseItemType(page, type.label);
	const warning = page.getByText(`You may already own this: a ${type.label} called “${name}”.`);
	await expect(warning).toBeVisible();
	await expect(page.getByRole('link', { name: 'Open it' })).toHaveAttribute(
		'href',
		new RegExp(`/items/${existing.id}$`)
	);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/own-form-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/own-form-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// A different name clears it, and the save is never held back.
	await page.getByLabel('Name').fill(`${name} again`);
	await expect(warning).toHaveCount(0);
	await page.getByLabel('Name').fill(name);
	await expect(warning).toBeVisible();
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page).toHaveURL(/\/items\/[0-9a-f-]+$/);
	// Left behind, an item changes what later specs see (the database is shared).
	trackItemFromUrl(page);
	await expect(page.getByText(name).first()).toBeVisible();
});

test('quick capture warns the same way, and the link opens the item', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Gizmo'));
	const name = uniqueName('Capture namesake');
	const existing = await makeItem(request, name, type.slug);

	await page.goto('/');
	const capture = await openQuickCapture(page);
	await capture.getByPlaceholder('Name…').fill(name);
	await chooseItemType(page, type.label);
	await expect(capture.getByText('You may already own this')).toBeVisible();

	await capture.getByRole('link', { name: 'Open it' }).click();
	await expect(page).toHaveURL(new RegExp(`/items/${existing.id}$`));
	await expect(capture).toBeHidden();
});

test('Add another copy makes a copy of the item you have and opens it', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Trinket'));
	const name = uniqueName('Copy me');
	await makeItem(request, name, type.slug);

	await page.goto('/items/new');
	await page.getByLabel('Name').fill(name);
	await chooseItemType(page, type.label);
	await expect(page.getByRole('button', { name: 'Add another copy' })).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/copy-warning-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/copy-warning-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await page.getByRole('button', { name: 'Add another copy' }).click();

	const dialog = page.getByRole('dialog', { name: 'Duplicate item' });
	await expect(dialog).toBeVisible();
	if (shots) await page.screenshot({ path: `${shots}/copy-dialog-desktop.png` });
	await dialog.getByRole('button', { name: 'Duplicate' }).click();

	await expect(page.getByText('Copy added')).toBeVisible();
	await expect(page).toHaveURL(/\/items\/[0-9a-f-]+$/);
	trackItemFromUrl(page);
	await expect(page.getByText(name).first()).toBeVisible();
});

test('quick capture offers the copy too, and closes behind it', async ({ page, request }) => {
	const type = await makeItemType(request, uniqueName('Doodad'));
	const name = uniqueName('Capture copy');
	await makeItem(request, name, type.slug);

	await page.goto('/');
	const capture = await openQuickCapture(page);
	await capture.getByPlaceholder('Name…').fill(name);
	await chooseItemType(page, type.label);
	await capture.getByRole('button', { name: 'Add another copy' }).click();
	await page
		.getByRole('dialog', { name: 'Duplicate item' })
		.getByRole('button', { name: 'Duplicate' })
		.click();

	await expect(page.getByText('Copy added')).toBeVisible();
	await expect(page).toHaveURL(/\/items\/[0-9a-f-]+$/);
	trackItemFromUrl(page);
	await expect(capture).toBeHidden();
});

test('a name a typo away is warned of as something like it, and still saves', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Gadget'));
	const letters = uniqueName('x')
		.replace(/\d/g, (digit) => 'abcdefghij'[Number(digit)])
		.replace(/\W+/g, '')
		.toLowerCase();
	const word = `hobbit${letters}`;
	const name = `The ${word}`;
	const existing = await makeItem(request, name, type.slug);
	// One letter wrong, in the middle of the word.
	const typo = `${word.slice(0, 5)}x${word.slice(6)}`;

	await page.goto('/items/new');
	await chooseItemType(page, type.label);
	await page.getByLabel('Name').fill(typo);

	await expect(
		page.getByText(`You may already own something like this: a ${type.label} called “${name}”.`)
	).toBeVisible();
	await expect(page.getByRole('link', { name: 'Open it' })).toHaveAttribute(
		'href',
		new RegExp(`/items/${existing.id}$`)
	);

	// It is not the same thing, so there is no copy of it to add.
	await expect(page.getByRole('button', { name: 'Add another copy' })).toHaveCount(0);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/own-close-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/own-close-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// A name that has nothing in common clears it, and the save is never held back.
	await page.getByLabel('Name').fill(uniqueName('Unrelated'));
	await expect(page.getByText('You may already own')).toHaveCount(0);
	await page.getByRole('button', { name: 'Save', exact: true }).click();
	await expect(page).toHaveURL(/\/items\/[0-9a-f-]+$/);
	trackItemFromUrl(page);
});
