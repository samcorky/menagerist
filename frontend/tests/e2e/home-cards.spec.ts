import { test, expect, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * Cards on Home: a person's own title, the items it looks at (all, or one collection) and its
 * totals, kept as the hidden per-person setting `home.cards`. The account is shared, so the
 * setting is cleared afterwards and each test makes its own collection.
 */
test.describe.configure({ mode: 'serial' });

const { makeCollection, makeItem, addToCollection, cleanUp } = ownedData();

test.afterEach(async ({ request }) => {
	await cleanUp(request);
	await request.delete('/api/v1/me/settings/home.cards');
});

const homeSection = (page: Page, name: string) =>
	page
		.locator('main [data-slot="collapsible"]')
		.filter({ has: page.getByRole('heading', { name, exact: true }) });

test('adds a card for a collection, totals its items split by tag, and keeps it', async ({
	page,
	request
}) => {
	const collection = await makeCollection(request, uniqueName('Shelf'));
	const ids: string[] = [];
	for (const name of ['One', 'Two']) {
		ids.push((await makeItem(request, uniqueName(name))).id);
	}
	await addToCollection(request, collection.id, ids);
	const title = uniqueName('Shelf card');

	await page.goto('/');
	await page.getByRole('button', { name: 'Add a card' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a card' });
	await dialog.getByLabel('Title').fill(title);
	await dialog.getByLabel('Looks at').selectOption({ label: collection.name });
	await dialog.getByRole('button', { name: 'Add card' }).click();

	const section = homeSection(page, title);
	await expect(section).toBeVisible();
	const totals = section.getByRole('region', { name: `Totals for ${title}` });
	await expect(totals).toContainText('No totals shown.');
	await totals.getByRole('button', { name: 'Add a total' }).click();
	const add = page.getByRole('dialog', { name: 'Add a total' });
	await add.getByLabel('Field').selectOption({ label: 'Number of items' });
	await add.getByLabel('Split by').selectOption('tag');
	await add.getByRole('button', { name: 'Add total' }).click();

	// Only the collection's two items are counted, not every item.
	await expect(totals.getByText('2', { exact: true }).first()).toBeVisible();
	const split = totals.getByRole('group', { name: 'Items by tag' });
	await expect(split.locator('dt')).toHaveText(['No tag']);
	await expect(split.locator('dd')).toHaveText(['2']);
	await page.screenshot({ path: test.info().outputPath('home-card.png') });

	await page.reload();
	await expect(
		homeSection(page, title).getByRole('group', { name: 'Items by tag' }).locator('dd')
	).toHaveText(['2']);
});

test('renames a card, then removes it and gets it back with Undo', async ({ page, request }) => {
	// Home shows its dashboard only when there is an item.
	await makeItem(request, uniqueName('Anything'));
	const title = uniqueName('Card');
	await page.goto('/');
	await page.getByRole('button', { name: 'Add a card' }).click();
	const dialog = page.getByRole('dialog', { name: 'Add a card' });
	await dialog.getByLabel('Title').fill(title);
	await dialog.getByRole('button', { name: 'Add card' }).click();
	await expect(homeSection(page, title)).toBeVisible();

	await homeSection(page, title)
		.getByRole('button', { name: `Edit ${title}` })
		.click();
	const renamed = `${title} renamed`;
	const edit = page.getByRole('dialog', { name: 'Edit card' });
	await edit.getByLabel('Title').fill(renamed);
	await edit.getByRole('button', { name: 'Save' }).click();
	await expect(homeSection(page, renamed)).toBeVisible();
	await expect(homeSection(page, title)).toHaveCount(0);

	await homeSection(page, renamed)
		.getByRole('button', { name: `Remove ${renamed} from Home` })
		.click();
	await expect(homeSection(page, renamed)).toHaveCount(0);
	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(homeSection(page, renamed)).toBeVisible();

	await page.reload();
	await expect(homeSection(page, renamed)).toBeVisible();
});

test('cards move up and down, the order is kept, and the ends cannot go further', async ({
	page,
	request
}) => {
	await makeItem(request, uniqueName('Something to total'));
	const titles = [uniqueName('First'), uniqueName('Second'), uniqueName('Third')];
	await page.goto('/');
	for (const title of titles) {
		await page.getByRole('button', { name: 'Add a card' }).click();
		const dialog = page.getByRole('dialog', { name: 'Add a card' });
		await dialog.getByLabel('Title').fill(title);
		await dialog.getByRole('button', { name: 'Add card' }).click();
		await expect(homeSection(page, title)).toBeVisible();
	}
	const order = () =>
		page
			.locator('main [data-slot="collapsible"] h2')
			.allInnerTexts()
			.then((all) => all.filter((t) => titles.includes(t)));
	await expect.poll(order).toEqual(titles);

	// The ends have nowhere to go.
	await expect(page.getByRole('button', { name: `Move ${titles[0]} up` })).toBeDisabled();
	await expect(page.getByRole('button', { name: `Move ${titles[2]} down` })).toBeDisabled();

	await page.getByRole('button', { name: `Move ${titles[2]} up` }).click();
	await expect.poll(order).toEqual([titles[0], titles[2], titles[1]]);
	await expect(page.getByRole('status').filter({ hasText: 'moved to place 2 of 3' })).toHaveCount(
		1
	);

	// Kept for next time, on every device: it is the saved setting.
	await page.reload();
	await expect.poll(order).toEqual([titles[0], titles[2], titles[1]]);
	await page.getByRole('button', { name: `Move ${titles[0]} down` }).click();
	await expect.poll(order).toEqual([titles[2], titles[0], titles[1]]);
});

test('a card that cannot be reordered because the save fails goes back', async ({
	page,
	request
}) => {
	await makeItem(request, uniqueName('Something to total'));
	const titles = [uniqueName('Alpha'), uniqueName('Beta')];
	await page.goto('/');
	for (const title of titles) {
		await page.getByRole('button', { name: 'Add a card' }).click();
		const dialog = page.getByRole('dialog', { name: 'Add a card' });
		await dialog.getByLabel('Title').fill(title);
		await dialog.getByRole('button', { name: 'Add card' }).click();
		await expect(homeSection(page, title)).toBeVisible();
	}
	await page.route('**/api/v1/me/settings', (route) =>
		route.request().method() === 'PATCH'
			? route.fulfill({ status: 500, json: { title: 'Server error' } })
			: route.continue()
	);

	await page.getByRole('button', { name: `Move ${titles[1]} up` }).click();

	// The failure is said, and the order is as it was.
	await expect(page.locator('[data-sonner-toast][data-type="error"]').first()).toBeVisible();
	const shown = await page
		.locator('main [data-slot="collapsible"] h2')
		.allInnerTexts()
		.then((all) => all.filter((t) => titles.includes(t)));
	expect(shown).toEqual(titles);
});

test('Home holds up to six cards and says so', async ({ page, request }) => {
	await makeItem(request, uniqueName('Anything'));
	const cards = Array.from({ length: 6 }, (_, i) => ({
		id: crypto.randomUUID(),
		title: `Card ${i + 1}`,
		collection: null,
		measures: []
	}));
	const saved = await request.patch('/api/v1/me/settings', {
		data: { values: { 'home.cards': cards } }
	});
	expect(saved.ok(), await saved.text()).toBeTruthy();

	await page.goto('/');
	// Marked disabled but still pressable, so pressing it can say why.
	await page.getByRole('button', { name: 'Add a card' }).click({ force: true });

	await expect(page.getByText('Home shows up to 6 cards. Remove one first.')).toBeVisible();
	await expect(page.getByRole('dialog', { name: 'Add a card' })).toHaveCount(0);
});
