import { test, expect, type Page } from './fixtures';
import {
	MOVIES,
	MUSIC,
	exampleData,
	install,
	nodeNamed,
	packCard,
	remove
} from './examples-helpers';

/**
 * Links between packs: Music's soundtrack connections to Movies appear once both are added, in
 * either order, and never block removal. Serial, and every test cleans up through the API.
 */
test.describe.configure({ mode: 'serial' });

const { cleanUp } = exampleData();

test.beforeEach(({ request }) => cleanUp(request));
test.afterEach(({ request }) => cleanUp(request));

/** The heading of one relationship's group of connection cards, which ends with its count. */
const group = (page: Page, label: string) =>
	page.getByRole('heading', { name: new RegExp(`^${label} \\d+$`) });

test('music and movies connect themselves and removal is never blocked', async ({
	page,
	request
}) => {
	await page.goto('/library/examples');
	await expect(packCard(page, 'Music: records, gigs and friends')).toContainText(
		'Also connects to Movies when both are added'
	);

	await install(page, MUSIC);
	await install(page, MOVIES);

	const film = await nodeNamed(request, 'Cold Harbour');
	await page.goto(`/items/${film.id}`);
	await expect(group(page, 'Soundtrack')).toBeVisible();
	await page.getByRole('link', { name: 'Night Drive' }).first().click();
	await expect(group(page, 'Soundtrack of')).toBeVisible();

	await page.goto('/library/examples');
	await remove(page, MOVIES);
	const record = await nodeNamed(request, 'Night Drive');
	await page.goto(`/items/${record.id}`);
	await expect(group(page, 'Soundtrack of')).toHaveCount(0);

	await page.goto('/library/examples');
	await install(page, MOVIES);
	await page.goto(`/items/${record.id}`);
	await expect(group(page, 'Soundtrack of')).toBeVisible();
});

test('adding movies first gives the same connections', async ({ page, request }) => {
	await install(page, MOVIES);
	await install(page, MUSIC);

	const record = await nodeNamed(request, 'Thirteen Bells');
	await page.goto(`/items/${record.id}`);
	await expect(group(page, 'Soundtrack of')).toBeVisible();
	await expect(page.getByRole('link', { name: 'Marmalade' }).first()).toBeVisible();
});
