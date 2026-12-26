import type { Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

const { makeItem, makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const SHOTS = process.env.SHOTS_DIR;

/** The page on desktop and on a phone, for a pull request. */
async function shoot(page: Page, name: string) {
	if (!SHOTS) return;
	await page.waitForTimeout(1500);
	await page.screenshot({ path: `${SHOTS}/${name}-desktop.png` });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(500);
	await page.screenshot({ path: `${SHOTS}/${name}-phone.png` });
	await page.setViewportSize({ width: 1280, height: 720 });
}

test('saved views: a connections map is kept by name, changed and put back', async ({
	page,
	request
}) => {
	const word = `kept${Date.now()}`;
	const film = await makeItemType(request, uniqueName('Film'));
	const alien = (await makeItem(request, `Alien ${word}`, film.slug)).id;
	const scott = (await makeItem(request, `Ridley ${word}`)).id;
	const joined = await request.post('/api/v1/edges', {
		data: { source_id: alien, target_id: scott, type: 'related-to' }
	});
	expect(joined.status(), await joined.text()).toBe(201);

	await page.goto(`/explore/connections?start=${alien}`);
	const line = page.getByRole('status').filter({ hasText: 'connection' });
	await expect(line).toHaveText('2 items · 1 connection');
	await page.getByRole('button', { name: 'Display' }).click();
	const arrows = page.getByRole('checkbox', { name: 'Arrows' });
	await arrows.click();
	await page.keyboard.press('Escape');

	await page.getByRole('button', { name: 'Save view' }).click();
	const dialog = page.getByRole('dialog', { name: 'Save view' });
	await dialog.getByRole('button', { name: 'Save view' }).click();
	await expect(dialog.getByText('Give the view a name.')).toBeVisible();
	await dialog.getByRole('textbox', { name: 'Name' }).fill(`Around Alien ${word}`);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/save-desktop.png` });
	await dialog.getByRole('button', { name: 'Save view' }).click();

	const slug = `around-alien-${word}`;
	await expect(page).toHaveURL(new RegExp(`/explore/views/${slug}$`));
	const heading = page.getByRole('heading', { level: 1 });
	await expect(heading).toHaveText(`Around Alien ${word}`);
	await expect(line).toHaveText('2 items · 1 connection');
	const bar = page.getByRole('region', { name: 'Changed view' });
	await expect(bar).toHaveCount(0);

	// A change is in the address, so a reload keeps it; undoing it by hand leaves nothing to save.
	const type = page.getByRole('combobox', { name: 'Item type' });
	await type.selectOption(film.slug);
	await expect(bar).toContainText('Changed since you saved it');
	await expect(line).toHaveText('1 item · 0 connections');
	await shoot(page, 'changed');
	await page.reload();
	await expect(bar).toBeVisible();
	await expect(line).toHaveText('1 item · 0 connections');
	await type.selectOption('');
	await expect(bar).toHaveCount(0);
	await expect(page).toHaveURL(new RegExp(`/explore/views/${slug}$`));

	// How it is drawn is its own: changing it here leaves the usual way as it was.
	await page.getByRole('button', { name: 'Display' }).click();
	await expect(arrows).toBeChecked();
	await arrows.click();
	await page.keyboard.press('Escape');
	await expect(bar).toBeVisible();
	// Left for an item and come back to, it is as it was left.
	await page.getByRole('button', { name: 'List', exact: true }).click();
	await page
		.getByRole('link', { name: `Ridley ${word}` })
		.first()
		.click();
	await expect(page).toHaveURL(/\/items\//);
	await page.goBack();
	await page.getByRole('button', { name: 'Picture' }).click();
	await expect(bar).toBeVisible();
	await bar.getByRole('button', { name: 'Back to saved' }).click();
	await expect(bar).toHaveCount(0);
	await page.getByRole('button', { name: 'Display' }).click();
	await expect(arrows).toBeChecked();
	await page.keyboard.press('Escape');

	// Updated, it opens that way from then on.
	await page.getByRole('button', { name: 'List', exact: true }).click();
	await bar.getByRole('button', { name: 'Update' }).click();
	await expect(bar).toHaveCount(0);
	await page.goto(`/explore/views/${slug}`);
	await expect(page.getByRole('list', { name: 'Items on the map' })).toBeVisible();

	// Saved as new, it is another one.
	await page.getByRole('button', { name: 'Picture' }).click();
	await bar.getByRole('button', { name: 'Save as new' }).click();
	await dialog.getByRole('textbox', { name: 'Name' }).fill(`Around Alien ${word}`);
	await dialog.getByRole('button', { name: 'Save view' }).click();
	await expect(page).toHaveURL(new RegExp(`/explore/views/${slug}-2$`));
	await shoot(page, 'view');

	for (const made of [slug, `${slug}-2`]) {
		expect((await request.delete(`/api/v1/views/${made}`)).status()).toBe(204);
	}
	await page.goto(`/explore/views/${slug}`);
	await expect(page.getByRole('alert')).toContainText('There is no view here');
});

test('saved views: a map opens where it was saved', async ({ page, request }) => {
	const word = `placed${Date.now()}`;
	const kept = await request.post('/api/v1/views', {
		data: {
			name: `Near London ${word}`,
			setup: {
				kind: 'map',
				q: word,
				position: { longitude: -0.1276, latitude: 51.5072, zoom: 9 }
			}
		}
	});
	expect(kept.status(), await kept.text()).toBe(201);
	const { slug } = await kept.json();

	await page.goto(`/explore/views/${slug}`);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(`Near London ${word}`);
	await expect(page.getByRole('searchbox', { name: 'Search your items' })).toHaveValue(word);
	const bar = page.getByRole('region', { name: 'Changed view' });
	const map = page.getByRole('region', { name: 'Map of your items' });
	await expect(map).toBeVisible();
	await page.waitForTimeout(1000);
	await expect(bar).toHaveCount(0);

	// Moved, it can be put back, or kept there.
	await page.getByRole('button', { name: 'Zoom in' }).click();
	await expect(bar).toBeVisible();
	await bar.getByRole('button', { name: 'Back to saved' }).click();
	await expect(bar).toHaveCount(0);
	await page.getByRole('button', { name: 'Zoom in' }).click();
	await bar.getByRole('button', { name: 'Update' }).click();
	await expect(bar).toHaveCount(0);
	const { setup } = await (await request.get(`/api/v1/views/${slug}`)).json();
	expect(setup.position.zoom).toBe(10);
	expect(setup.position.latitude).toBeCloseTo(51.5072, 1);

	// Closer than the tiles go, it is as close as it can be, and not changed for that.
	const close = { ...setup, position: { ...setup.position, zoom: 23.5 } };
	const put = await request.patch(`/api/v1/views/${slug}`, { data: { setup: close } });
	expect(put.ok(), await put.text()).toBeTruthy();
	await page.goto('/explore');
	await page.goto(`/explore/views/${slug}`);
	await expect(map).toBeVisible();
	await page.waitForTimeout(1000);
	await expect(bar).toHaveCount(0);
	await shoot(page, 'map');

	expect((await request.delete(`/api/v1/views/${slug}`)).status()).toBe(204);
});
