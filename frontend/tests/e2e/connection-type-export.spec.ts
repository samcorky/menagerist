import { test, expect } from './fixtures';
import { confirmExport, uniqueName } from './helpers';

/** Connection types can be saved as a file from their own page. */
test('exports a connection type from its row', async ({ page, request }) => {
	const label = uniqueName('Signed by');
	const created = await request.post('/api/v1/edge-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			reverse_label: 'Signed',
			directional: true
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const id = ((await created.json()) as { id: string }).id;

	try {
		await page.goto('/library/connection-types');
		const row = page.getByRole('listitem').filter({ hasText: label });
		const download = page.waitForEvent('download');
		await row.getByRole('button', { name: 'Export connection type' }).click();
		await confirmExport(page, '1 connection type');
		const file = await download;

		expect(file.suggestedFilename()).toMatch(new RegExp(`^${label} \\d{4}-\\d{2}-\\d{2}\\.json$`));
		const path = await file.path();
		const body = JSON.parse(await (await import('node:fs/promises')).readFile(path, 'utf8')) as {
			version: number;
			relationship_types: { ref: string }[];
		};
		expect(body.version).toBe(3);
		expect(body.relationship_types.map((t) => t.ref)).toEqual([id]);
	} finally {
		await request.delete(`/api/v1/edge-types/${id}`);
	}
});

/** Several connection types go in one file, as item types do. */
test('exports the connection types chosen, together', async ({ page, request }) => {
	const labels = [uniqueName('Lent by'), uniqueName('Given by')];
	const ids: string[] = [];
	try {
		for (const label of labels) {
			const created = await request.post('/api/v1/edge-types', {
				data: {
					slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
					label,
					directional: true
				}
			});
			expect(created.status(), await created.text()).toBe(201);
			ids.push(((await created.json()) as { id: string }).id);
		}

		await page.goto('/library/connection-types');
		for (const label of labels) {
			await page.getByRole('checkbox', { name: `Select ${label}` }).check();
		}
		await expect(page.getByText('2 connection types selected.')).toBeVisible();
		const download = page.waitForEvent('download');
		await page.getByRole('button', { name: 'Export 2 connection types' }).click();
		await confirmExport(page, '2 connection types');
		const file = await download;
		await expect(page.getByText('2 connection types selected.')).toHaveCount(0);

		expect(file.suggestedFilename()).toMatch(/^Connection types \d{4}-\d{2}-\d{2}\.json$/);
		const body = JSON.parse(
			await (await import('node:fs/promises')).readFile(await file.path(), 'utf8')
		) as { relationship_types: { ref: string }[] };
		expect(body.relationship_types.map((t) => t.ref).sort()).toEqual([...ids].sort());
	} finally {
		for (const id of ids) await request.delete(`/api/v1/edge-types/${id}`);
	}
});
