import { expect, test, type Page } from './fixtures';

/**
 * What the person's runs leave for them: a count on Sources in the sidebar and a page listing it.
 * The sources and the runs are answered by the page.
 */
const providers = [
	{
		key: 'wikidata',
		label: 'Wikidata',
		needs_api_key: false,
		kinds: [{ key: 'person', label: 'People' }],
		attribution: null,
		website: null
	}
];

const run = (id: string, over: Record<string, unknown>) => ({
	id,
	kind: 'link',
	status: 'finished',
	total: 4,
	done: 4,
	linked: 2,
	to_review: 0,
	to_fill: 0,
	filled: 0,
	found_nothing: 0,
	found: 0,
	failed: 0,
	created_at: '2026-12-18T09:00:00Z',
	started_at: '2026-12-18T09:00:00Z',
	finished_at: '2026-12-18T09:05:00Z',
	undone_at: null,
	failure: null,
	...over
});

async function answer(page: Page) {
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/runs?*', (route) =>
		route.fulfill({
			json: [
				run('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21', { to_review: 2 }),
				run('01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e22', { kind: 'fill', to_fill: 3 })
			]
		})
	);
}

async function shot(page: Page, file: string) {
	const dir = process.env.SHOTS_DIR;
	if (dir) await page.screenshot({ path: `${dir}/${file}.png` });
}

test.afterEach(async ({ request }) => {
	// The e2e account is shared: leave its preferences as they were found.
	await request.post('/api/v1/me/memory/sources.waiting_seen/sync', {
		data: { entries: [{ key: 'seen', value: {}, removed: true }] }
	});
});

test('Sources shows how many items wait, and the page lists where', async ({ page }) => {
	await answer(page);
	await page.goto('/sources');

	const sources = page.getByRole('link', { name: /Sources/ });
	await expect(sources.getByLabel('5 waiting')).toBeVisible();
	await expect(page.getByRole('link', { name: '5 items are waiting for you' })).toBeVisible();
	await page.waitForLoadState('networkidle');
	await shot(page, 'waiting-sources-desktop');

	await page.getByRole('link', { name: '5 items are waiting for you' }).click();
	await expect(page.getByRole('heading', { name: 'Waiting for you' })).toBeVisible();
	const matches = page.getByRole('region', { name: 'Matches to confirm' });
	await expect(matches.getByText('2 items need you')).toBeVisible();
	const fills = page.getByRole('region', { name: 'Ready to fill in' });
	await expect(fills.getByText('3 items have details to fill in')).toBeVisible();
	await page.waitForLoadState('networkidle');
	await shot(page, 'waiting-page-desktop');

	await page.setViewportSize({ width: 390, height: 844 });
	await page.waitForTimeout(300);
	await shot(page, 'waiting-page-phone');
});

test('nothing is drawn on Sources while nothing waits', async ({ page }) => {
	await page.route('**/api/v1/enrichment/sources', (route) => route.fulfill({ json: providers }));
	await page.route('**/api/v1/enrichment/runs?*', (route) => route.fulfill({ json: [] }));
	await page.goto('/sources/findings');

	await expect(page.getByText('Nothing is waiting.')).toBeVisible();
	await expect(page.getByLabel(/waiting$/)).toHaveCount(0);
});

test('opening the page clears the count, and it stays clear after a reload', async ({ page }) => {
	await answer(page);
	await page.goto('/sources');
	const sources = page.getByRole('link', { name: /Sources/ });
	await expect(sources.getByLabel('5 waiting')).toBeVisible();

	await page.getByRole('link', { name: '5 items are waiting for you' }).click();
	await expect(page.getByRole('heading', { name: 'Waiting for you' })).toBeVisible();
	await expect(sources.getByLabel(/waiting$/)).toHaveCount(0);

	await page.reload();
	await expect(page.getByRole('heading', { name: 'Waiting for you' })).toBeVisible();
	await page.goto('/sources');
	await expect(page.getByRole('link', { name: '5 items are waiting for you' })).toBeVisible();
	await expect(sources.getByLabel(/waiting$/)).toHaveCount(0);
});
