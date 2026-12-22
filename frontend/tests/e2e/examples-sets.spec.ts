import { test, expect } from './fixtures';
import { installViaApi, removeViaApi } from './examples-helpers';

/** The Sets example pack: how many of a set you own, and the volumes still missing (#346). */

test.afterEach(async ({ request }) => {
	await request.delete('/api/v1/examples/sets/installation');
});

test('a set reads how many you own of how many, and a collection lists what is missing', async ({
	page,
	request
}) => {
	await installViaApi(request, 'sets');

	await page.goto('/items?q=Marrowby');
	// The card reads the worked-out counts too.
	await expect(page.getByText('4 of 6')).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/cards-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/cards-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await page.getByRole('link', { name: 'The Marrowby Mysteries' }).first().click();
	const have = page.getByText('Have', { exact: true }).locator('xpath=..');
	await expect(have).toContainText('4 of 6');
	await expect(have.getByRole('progressbar', { name: 'Have: 4 of 6' })).toBeVisible();
	await expect(page.getByText('Members', { exact: true }).locator('xpath=..')).toContainText('6');

	if (shots) {
		await page.screenshot({ path: `${shots}/set-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await have.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/set-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await page.goto('/collections');
	await page
		.getByRole('link', { name: /Still missing/ })
		.first()
		.click();
	for (const name of ['Bramley', 'The Last Garden Party', 'The Tuesday Poisoning']) {
		await expect(page.getByRole('link', { name }).first()).toBeVisible();
	}
	await expect(page.getByRole('link', { name: 'Drummer Boy' })).toHaveCount(0);
	if (shots) {
		await page.screenshot({ path: `${shots}/missing-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/missing-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// The collection of sets totals what is owned out of what the sets hold: 11 of 14.
	await page.goto('/collections');
	await page
		.getByRole('link', { name: /^Sets\b/ })
		.first()
		.click();
	const totals = page.getByRole('region', { name: /totals/i }).first();
	await expect(totals).toContainText('11 of 14');
	await expect(totals.getByRole('progressbar', { name: /11 of 14/ })).toBeVisible();
	if (shots) {
		await page.screenshot({ path: `${shots}/sets-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/sets-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	await removeViaApi(request, 'sets');
});
