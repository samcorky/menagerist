import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { confirmExport, uniqueName } from './helpers';

/** Saved fields: collapsible sections, one More menu for the page-level actions, icon row actions. */
const sectionToggle = (page: Page, name: RegExp) => page.getByRole('button', { name });

/** Saves a list of the person's own through the API and returns its id and unique label. */
async function seedList(request: APIRequestContext) {
	const label = uniqueName('Grades');
	const res = await request.post('/api/v1/presets', {
		data: { kind: 'choice_list', label, definition: { options: ['Mint', 'Good'] } }
	});
	expect(res.status(), await res.text()).toBe(201);
	return { id: ((await res.json()) as { id: string }).id, label };
}

test('sections fold away and stay folded after a reload', async ({ page }) => {
	await page.goto('/library/saved-fields');
	const lists = sectionToggle(page, /^Lists\b/);
	await expect(lists).toHaveAttribute('aria-expanded', 'true');
	await lists.click();
	await expect(lists).toHaveAttribute('aria-expanded', 'false');
	await page.reload();
	await expect(sectionToggle(page, /^Lists\b/)).toHaveAttribute('aria-expanded', 'false');
	await sectionToggle(page, /^Lists\b/).click();
	await expect(sectionToggle(page, /^Lists\b/)).toHaveAttribute('aria-expanded', 'true');
});

test('Import and Export all live in the More menu', async ({ page }) => {
	await page.goto('/library/saved-fields');
	await page.getByRole('button', { name: 'More actions', exact: true }).click();
	await expect(page.getByRole('menuitem', { name: 'Import', exact: true })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: 'Export all', exact: true })).toBeVisible();
	await expect(page.getByRole('menuitemcheckbox')).toHaveCount(0);
});

test('each section has its own import and export icons', async ({ page }) => {
	await page.goto('/library/saved-fields');
	for (const name of ['lists', 'fields', 'field groups']) {
		await expect(page.getByRole('button', { name: `Import ${name}`, exact: true })).toBeVisible();
		await expect(page.getByRole('button', { name: `Export ${name}`, exact: true })).toBeVisible();
	}
});

test('row actions keep their names, with Export and Copy in an overflow menu', async ({
	page,
	request
}) => {
	const list = await seedList(request);
	try {
		await page.goto('/library/saved-fields');
		const row = page.getByRole('listitem').filter({ hasText: list.label });
		await expect(row).toBeVisible();
		await expect(row.getByText('Built-in')).toHaveCount(0);
		await row.getByRole('button', { name: `More actions for ${list.label}` }).click();
		await expect(page.getByRole('menuitem', { name: 'Export', exact: true })).toBeVisible();
		await expect(page.getByRole('menuitem', { name: 'Copy', exact: true })).toBeVisible();
		await page.keyboard.press('Escape');
		await expect(row.getByRole('button', { name: /^Delete / })).toBeEnabled();
	} finally {
		await request.delete(`/api/v1/presets/${list.id}`);
	}
});

test('exporting one says what the file holds before saving it', async ({ page, request }) => {
	const list = await seedList(request);
	try {
		await page.goto('/library/saved-fields');
		const row = page.getByRole('listitem').filter({ hasText: list.label });
		await row.getByRole('button', { name: `More actions for ${list.label}` }).click();
		const download = page.waitForEvent('download');
		await page.getByRole('menuitem', { name: 'Export', exact: true }).click();
		await confirmExport(page, '1 saved field');
		const file = await download;
		expect(file.suggestedFilename()).toMatch(
			new RegExp(`^${list.label} \\d{4}-\\d{2}-\\d{2}\\.json$`)
		);
	} finally {
		await request.delete(`/api/v1/presets/${list.id}`);
	}
});

test('Try it opens a live example under the row', async ({ page, request }) => {
	const list = await seedList(request);
	try {
		await page.goto('/library/saved-fields');
		const row = page.getByRole('listitem').filter({ hasText: list.label });
		const tryIt = row.getByRole('button', { name: 'Try it' });
		await tryIt.click();
		await expect(tryIt).toHaveAttribute('aria-expanded', 'true');
	} finally {
		await request.delete(`/api/v1/presets/${list.id}`);
	}
});

test('a section with more than ten rows pages with Previous and Next, newest first', async ({
	page,
	request
}) => {
	test.setTimeout(120_000);
	const prefix = uniqueName('Paged').replace(/\W+/g, '');
	const ids: string[] = [];
	try {
		for (let n = 1; n <= 12; n++) {
			const res = await request.post('/api/v1/presets', {
				data: {
					kind: 'choice_list',
					label: `${prefix} ${String(n).padStart(2, '0')}`,
					definition: { options: ['a', 'b'] }
				}
			});
			expect(res.status(), await res.text()).toBe(201);
			ids.push(((await res.json()) as { id: string }).id);
		}

		await page.goto('/library/saved-fields');
		// Other specs share this database, so only the shape of the range is fixed.
		const nav = page.getByRole('navigation', { name: 'Saved list pages' });
		const range = nav.getByTestId('page-range');
		const previous = nav.getByRole('button', { name: 'Previous' });
		const next = nav.getByRole('button', { name: 'Next' });

		await expect(range).toHaveText(/^1–10 (of \d+ )?saved lists$/);
		// Newest first: the last one made leads, and the first one made is on a later page.
		await expect(page.getByRole('listitem').filter({ hasText: `${prefix} 12` })).toBeVisible();
		await expect(previous).toBeDisabled();
		await expect(next).toBeEnabled();
		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await nav.scrollIntoViewIfNeeded();
			await page.screenshot({ path: `${shots}/saved-fields-paged.png` });
		}

		await next.click();
		await expect(range).toHaveText(/^11–\d+ (of \d+ )?saved lists$/);
		await expect(page.getByRole('listitem').filter({ hasText: `${prefix} 12` })).toHaveCount(0);
		await expect(previous).toBeEnabled();

		await previous.click();
		await expect(range).toHaveText(/^1–10 (of \d+ )?saved lists$/);
		await expect(page.getByRole('listitem').filter({ hasText: `${prefix} 12` })).toBeVisible();
	} finally {
		for (const id of ids) await request.delete(`/api/v1/presets/${id}`);
	}
});

test('Edit list shows what was changed on the list, newest first', async ({ page, request }) => {
	const list = await seedList(request);
	try {
		await request.patch(`/api/v1/presets/${list.id}`, {
			data: { definition: { options: ['Mint', 'Good', 'Fair'] } }
		});
		await request.patch(`/api/v1/presets/${list.id}`, { data: { label: `${list.label} 2` } });

		await page.goto('/library/saved-fields');
		const row = page.getByRole('listitem').filter({ hasText: list.label });
		await row.getByRole('button', { name: `Edit ${list.label} 2` }).click();
		const dialog = page.getByRole('dialog', { name: 'Edit list' });
		const card = dialog.getByTestId('preset-history');
		await card.getByRole('button', { name: 'Show' }).click();

		const entries = card.getByRole('listitem');
		await expect(entries).toHaveCount(3);
		await expect(entries.first()).toContainText('Label');
		await expect(entries.nth(1)).toContainText('Contents');
		await expect(entries.nth(2)).toContainText('Created');
		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await card.scrollIntoViewIfNeeded();
			await page.screenshot({ path: `${shots}/desktop-preset-history.png` });
			await page.setViewportSize({ width: 360, height: 740 });
			await page.reload();
			await row.getByRole('button', { name: 'More actions' }).waitFor();
			await row.getByRole('button', { name: `Edit ${list.label} 2` }).click();
			await card.getByRole('button', { name: 'Show' }).click();
			await card.scrollIntoViewIfNeeded();
			await page.screenshot({ path: `${shots}/phone-preset-history.png` });
		}
	} finally {
		await request.delete(`/api/v1/presets/${list.id}`);
	}
});

test('Edit list can put back an earlier change to the list', async ({ page, request }) => {
	const list = await seedList(request);
	try {
		await request.patch(`/api/v1/presets/${list.id}`, {
			data: { definition: { options: ['Mint', 'Good', 'Fair'] } }
		});

		await page.goto('/library/saved-fields');
		const row = page.getByRole('listitem').filter({ hasText: list.label });
		await row.getByRole('button', { name: `Edit ${list.label}` }).click();
		const card = page.getByRole('dialog', { name: 'Edit list' }).getByTestId('preset-history');
		await card.getByRole('button', { name: 'Show' }).click();
		const newest = card.getByRole('listitem').first();
		await newest.getByRole('button', { name: 'Undo this change' }).click();
		await newest.getByRole('button', { name: 'Undo', exact: true }).click();

		await expect(page.getByRole('dialog', { name: 'Edit list' })).toBeHidden();
		const held = await request.get(`/api/v1/presets/${list.id}`);
		expect(
			((await held.json()) as { definition: { options: string[] } }).definition.options
		).toEqual(['Mint', 'Good']);
	} finally {
		await request.delete(`/api/v1/presets/${list.id}`);
	}
});
