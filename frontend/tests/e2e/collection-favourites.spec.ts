import { test, expect } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A person's own favourite collections (#1561): the star on a collection's page, the star on its
 * card, and the Collections page asked for favourites only. It survives a reload.
 */
const { makeCollection, makeItem, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

test('a collection can be favourited, shows on its card, and is found by the Favourites filter', async ({
	page,
	request
}) => {
	const liked = await makeCollection(request, uniqueName('Liked shelf'));
	const plain = await makeCollection(request, uniqueName('Plain shelf'));
	const shots = process.env.SHOTS_DIR;

	// The star on the collection's own page.
	await page.goto(`/collections/${liked.id}`);
	const star = page.getByRole('button', { name: 'Favourite' });
	await expect(star).toHaveAttribute('aria-pressed', 'false');
	await star.click();
	await expect(star).toHaveAttribute('aria-pressed', 'true');
	await page.reload();
	await expect(page.getByRole('button', { name: 'Favourite' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	if (shots) await page.screenshot({ path: `${shots}/favourite-collection-page-desktop.png` });

	// The card says so, and the filter keeps only the favourites.
	await page.goto('/collections');
	const likedCard = page.getByRole('link', { name: new RegExp(liked.name) });
	const plainCard = page.getByRole('link', { name: new RegExp(plain.name) });
	await expect(likedCard).toContainText('Favourite');
	await expect(plainCard).not.toContainText('Favourite');

	await page.getByRole('button', { name: 'Favourites' }).click();
	await expect(page).toHaveURL(/favourites=1/);
	await expect(likedCard).toBeVisible();
	await expect(plainCard).toHaveCount(0);
	await page.reload();
	await expect(page.getByRole('button', { name: 'Favourites' })).toHaveAttribute(
		'aria-pressed',
		'true'
	);
	await expect(plainCard).toHaveCount(0);
	if (shots) await page.screenshot({ path: `${shots}/favourite-collections-desktop.png` });

	// Taking the star off puts it back among the rest.
	await page.goto(`/collections/${liked.id}`);
	await page.getByRole('button', { name: 'Favourite' }).click();
	await expect(page.getByRole('button', { name: 'Favourite' })).toHaveAttribute(
		'aria-pressed',
		'false'
	);
	await page.goto('/collections?favourites=1');
	await expect(page.getByText('No favourite collections yet')).toBeVisible();
	await page.getByRole('button', { name: 'Show all collections' }).click();
	await expect(plainCard).toBeVisible();
	await expect(page).not.toHaveURL(/favourites=1/);

	if (shots) {
		await request.patch(`/api/v1/collections/${liked.id}`, { data: { favourite: true } });
		await page.setViewportSize({ width: 390, height: 844 });
		await page.goto('/collections');
		await expect(likedCard).toContainText('Favourite');
		await page.screenshot({ path: `${shots}/favourite-collections-phone.png` });
		await page.goto(`/collections/${liked.id}`);
		await expect(page.getByRole('button', { name: 'Favourite' })).toHaveAttribute(
			'aria-pressed',
			'true'
		);
		await page.screenshot({ path: `${shots}/favourite-collection-page-phone.png` });
	}
});

test('Home lists favourite collections, and shows nothing extra without any', async ({
	page,
	request
}) => {
	const liked = await makeCollection(request, uniqueName('Liked shelf'));
	const plain = await makeCollection(request, uniqueName('Plain shelf'));
	await makeItem(request, uniqueName('Home needs an item'));
	const group = page.locator('main [data-slot="collapsible"]').filter({
		has: page.getByRole('heading', { name: 'Favourite collections', exact: true })
	});

	await page.goto('/');
	await expect(page.getByRole('heading', { name: 'Newly added' })).toBeVisible();
	await expect(group).toHaveCount(0);

	const res = await request.patch(`/api/v1/collections/${liked.id}`, {
		data: { favourite: true }
	});
	expect(res.ok(), await res.text()).toBeTruthy();

	await page.reload();
	await expect(group).toBeVisible();
	await expect(group.getByRole('link', { name: new RegExp(liked.name) })).toBeVisible();
	await expect(group.getByRole('link', { name: new RegExp(plain.name) })).toHaveCount(0);

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await group.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/home-favourite-collections-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await group.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/home-favourite-collections-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await group.getByRole('link', { name: new RegExp(liked.name) }).click();
	await expect(page).toHaveURL(new RegExp(`/collections/`));
});
