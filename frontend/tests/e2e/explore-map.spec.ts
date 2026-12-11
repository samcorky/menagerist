import { test, expect } from './fixtures';

test('explore: places show on a map, and one opens its item', async ({ page, request }) => {
	// A word only these items hold, so other tests' places stay off the map.
	const word = `mapped${Date.now()}`;
	for (const [name, attributes] of [
		['Plaque', { spot: { lat: 50.2632, lon: -5.051 } }],
		['Post box', { spot: { lat: 57.4778, lon: -4.2247 } }],
		['Postcard', {}]
	] as const) {
		const made = await request.post('/api/v1/nodes', {
			data: { name: `${name} ${word}`, attributes }
		});
		expect(made.status(), await made.text()).toBe(201);
	}

	await page.goto('/explore');
	await page.getByRole('link', { name: 'Map' }).filter({ hasText: 'where your items are' }).click();
	await page.getByRole('searchbox', { name: 'Search your items' }).fill(word);
	// The map is still on the whole world or wherever it opened: bring the matches into view.
	const count = page.getByRole('status').filter({ hasText: 'in view' });
	await expect(count).toContainText('1 item has no place');

	const map = page.getByTestId('cluster-map');
	await page.goto(`/explore/map?q=${word}`);
	await expect(count).toHaveText('2 places in view · 1 item has no place');
	await expect(map.locator('.place-pin')).toHaveCount(2);

	await map.getByRole('button', { name: `Plaque ${word}` }).click();
	const card = page.getByRole('dialog', { name: 'At this place' });
	await card.getByRole('link', { name: `Plaque ${word}` }).click();
	await expect(page).toHaveURL(/\/items\//);
	await expect(page.getByText(`Plaque ${word}`)).toBeVisible();

	// Back finds the map as it was left.
	await page.goBack();
	await expect(map.locator('.place-pin')).toHaveCount(2);
});

test('explore: places at one spot are counted, and listed when tapped', async ({
	page,
	request
}) => {
	const word = `stacked${Date.now()}`;
	for (const name of ['First', 'Second']) {
		const made = await request.post('/api/v1/nodes', {
			data: { name: `${name} ${word}`, attributes: { spot: { lat: 51.5074, lon: -0.1278 } } }
		});
		expect(made.status(), await made.text()).toBe(201);
	}

	await page.goto(`/explore/map?q=${word}`);
	await page.getByTestId('cluster-map').getByRole('button', { name: '2 places' }).click();
	const card = page.getByRole('dialog', { name: 'At this place' });
	await expect(card.getByRole('link')).toHaveCount(2);

	await page.keyboard.press('Escape');
	await expect(card).toHaveCount(0);
});

test('explore: says when a search has no places, rather than none here', async ({ page }) => {
	await page.goto(`/explore/map?q=nowhere${Date.now()}`);
	await expect(page.getByText('Nothing that matches has a place')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Show all' })).toHaveCount(0);
});
