import { E2E_ADMIN, expect, test } from './fixtures';

const unique = (label: string) =>
	`${label} ${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

test('an administrator can give a token read access to the metrics', async ({
	page,
	request,
	playwright,
	baseURL
}, testInfo) => {
	const name = unique('Metrics check');
	await page.goto('/settings/account');
	await expect(page.getByRole('heading', { name: 'Personal access tokens' })).toBeVisible();
	try {
		await page.getByRole('button', { name: 'New token' }).click();
		const dialog = page.getByRole('dialog', { name: 'New token' });
		await expect(dialog).toBeVisible();
		await dialog.getByRole('button', { name: 'Advanced' }).click();

		// Reading the collection does not include it, and it does not include the collection.
		const metrics = dialog.getByLabel('Metrics access', { exact: true });
		await expect(metrics).toHaveValue('none');
		await expect(metrics.getByRole('option')).toHaveText(['No access', 'Read']);
		await dialog.getByRole('radio', { name: 'Metrics only' }).check();
		await expect(metrics).toHaveValue('read');
		await expect(dialog.getByRole('radio', { name: 'Metrics only' })).toHaveAccessibleDescription(
			/can't read your collection/
		);
		const others = ['Items', 'Item types', 'Collections', 'Media', 'Presets'];
		for (const area of [...others, 'Example packs', 'Catalogue', 'Files']) {
			await expect(dialog.getByLabel(`${area} access`, { exact: true })).toHaveValue('none');
		}
		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await dialog.getByRole('button', { name: 'Advanced' }).click();
			await page.screenshot({ path: `${shots}/metrics-only-${testInfo.project.name}.png` });
		}
		await dialog.getByLabel('Name', { exact: true }).fill(name);
		await dialog.getByLabel('Your password').fill(E2E_ADMIN.password);
		await dialog.getByRole('button', { name: 'Create token' }).click();

		const panel = page.getByRole('dialog', { name: 'Your new token' });
		const secret = await panel.getByLabel('Token', { exact: true }).inputValue();
		await page.getByRole('button', { name: 'Done' }).click();
		// A phone lists tokens as cards, not a table, so look in the whole card.
		await expect(page.locator('section[aria-labelledby="tokens-heading"]')).toContainText(
			`${name}`
		);
		await expect(page.locator('section[aria-labelledby="tokens-heading"]')).toContainText(
			'Read metrics'
		);
		if (shots) {
			await page.locator('section[aria-labelledby="tokens-heading"]').screenshot({
				path: `${shots}/token-metrics-${testInfo.project.name}.png`
			});
		}

		// The e2e servers leave metrics off, so the token is accepted and the answer is 404.
		const api = await playwright.request.newContext({
			baseURL,
			storageState: { cookies: [], origins: [] },
			extraHTTPHeaders: { Authorization: `Bearer ${secret}` }
		});
		try {
			const response = await api.get('/api/v1/system/metrics');
			expect(response.status()).toBe(404);
			expect((await response.json()).detail).toBe('Metrics are not turned on for this deployment.');
			// Not the permission it was given: another admin area stays refused.
			expect((await api.get('/api/v1/system/version/detail')).status()).toBe(403);
			expect((await api.get('/api/v1/nodes')).status()).toBe(403);
		} finally {
			await api.dispose();
		}
	} finally {
		const tokens = (await (await request.get('/api/v1/me/tokens')).json()) as {
			id: string;
			name: string;
		}[];
		for (const token of tokens) {
			if (token.name === name) await request.delete(`/api/v1/me/tokens/${token.id}`);
		}
	}
});

test('a token without the grant is refused the metrics whatever the setting', async ({
	request,
	playwright,
	baseURL
}) => {
	const name = unique('No metrics check');
	const created = await request.post('/api/v1/me/tokens', {
		data: { name, password: E2E_ADMIN.password, grants: ['graph:item:read'] }
	});
	expect(created.status()).toBe(201);
	const { id, token } = (await created.json()) as { id: string; token: string };
	const api = await playwright.request.newContext({
		baseURL,
		storageState: { cookies: [], origins: [] },
		extraHTTPHeaders: { Authorization: `Bearer ${token}` }
	});
	try {
		expect((await api.get('/api/v1/system/metrics')).status()).toBe(403);
	} finally {
		await api.dispose();
		await request.delete(`/api/v1/me/tokens/${id}`);
	}
});
