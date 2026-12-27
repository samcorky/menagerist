import { test, expect } from './fixtures';
import { installViaApi } from './examples-helpers';

/** Saved views an example pack brings: they open on what the pack made (#1767). */

test.afterEach(async ({ request }) => {
	await request.delete('/api/v1/examples/conventions/installation');
});

test('the conventions pack brings its signings along time and its conventions on a map', async ({
	page,
	request
}) => {
	await installViaApi(request, 'conventions');
	const shots = process.env.SHOTS_DIR;

	await page.goto('/explore/views/signings-by-guest');
	await expect(page.getByRole('heading', { name: 'Signings by guest' })).toBeVisible();
	const bands = page.getByRole('list', { name: 'Lanes along time' }).getByRole('listitem');
	await expect(bands.filter({ hasText: 'Delphine Okafor' })).toBeVisible();
	if (shots) {
		await page.screenshot({ path: `${shots}/signings-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/signings-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.goto('/explore/views/conventions-on-the-map');
	await expect(page.getByRole('heading', { name: 'Conventions on the map' })).toBeVisible();
	await expect(page.getByRole('status').filter({ hasText: '6 places in view' })).toBeVisible();
	if (shots) {
		await page.screenshot({ path: `${shots}/map-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/map-phone.png` });
	}
});
