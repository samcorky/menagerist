import { expect, test } from './fixtures';

const SHOTS = process.env.SHOTS_DIR;

test('saved views: listed on Explore, renamed, deleted, brought back and found by search', async ({
	page,
	request
}) => {
	const word = `shelf${Date.now()}`;
	const made: string[] = [];
	for (const [name, kind] of [
		['Filmed near London', 'map'],
		['Around Ridley Scott', 'connections']
	]) {
		const saved = await request.post('/api/v1/views', {
			data: { name: `${name} ${word}`, setup: { kind, q: word } }
		});
		expect(saved.status(), await saved.text()).toBe(201);
		made.push((await saved.json()).id);
	}

	await page.goto('/explore');
	const list = page.getByRole('region', { name: 'Saved views' });
	const near = list.getByRole('link', { name: `Filmed near London ${word}` });
	await expect(near).toBeVisible();
	await expect(list.getByRole('link', { name: `Around Ridley Scott ${word}` })).toBeVisible();
	if (SHOTS) {
		await page.screenshot({ path: `${SHOTS}/list-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await page.waitForTimeout(300);
		await page.screenshot({ path: `${SHOTS}/list-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}

	// A new name leaves the link alone until the link is changed too.
	const options = (name: string) => page.getByRole('button', { name: `Options for ${name}` });
	await options(`Filmed near London ${word}`).click();
	await page.getByRole('menuitem', { name: 'Edit name and link' }).click();
	const dialog = page.getByRole('dialog', { name: 'Edit view' });
	await expect(dialog.getByRole('textbox', { name: 'Slug' })).toHaveValue(
		`filmed-near-london-${word}`
	);
	await dialog.getByRole('textbox', { name: 'Slug' }).fill(`around-ridley-scott-${word}`);
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(dialog.getByRole('alert')).toContainText('already exists');
	// The dialog stays while the link is made again, though the row under it changes.
	await dialog.getByRole('button', { name: 'Regenerate from name' }).click();
	await expect(dialog.getByRole('textbox', { name: 'Slug' })).toHaveValue(
		`filmed-near-london-${word}`
	);
	await dialog.getByRole('textbox', { name: 'Name' }).fill(`London ${word}`);
	await dialog.getByRole('textbox', { name: 'Slug' }).fill(`london-${word}`);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/edit-desktop.png` });
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(dialog).toBeHidden();
	await list.getByRole('link', { name: `London ${word}`, exact: true }).click();
	await expect(page).toHaveURL(new RegExp(`/explore/views/london-${word}$`));

	// Renamed on its own page, with a change not yet saved, it keeps both.
	const heading = page.getByRole('heading', { level: 1 });
	await expect(heading).toHaveText(`London ${word}`);
	await page.getByRole('searchbox', { name: 'Search your items' }).fill('other');
	const bar = page.getByRole('region', { name: 'Changed view' });
	await expect(bar).toBeVisible();
	await options(`London ${word}`).click();
	await page.getByRole('menuitem', { name: 'Edit name and link' }).click();
	await dialog.getByRole('textbox', { name: 'Name' }).fill(`Paris ${word}`);
	await dialog.getByRole('button', { name: 'Save' }).click();
	await expect(heading).toHaveText(`Paris ${word}`);
	await expect(bar).toBeVisible();
	await options(`Paris ${word}`).click();
	await page.getByRole('menuitem', { name: 'Edit name and link' }).click();
	await dialog.getByRole('button', { name: 'Regenerate from name' }).click();
	await expect(dialog.getByRole('textbox', { name: 'Slug' })).toHaveValue(`paris-${word}`);
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(page).toHaveURL(new RegExp(`/explore/views/paris-${word}\\?.*edited=1`));

	// The link it had is free for another, which is then what it opens.
	await bar.getByRole('button', { name: 'Save as new' }).click();
	const saving = page.getByRole('dialog', { name: 'Save view' });
	await saving.getByRole('textbox', { name: 'Name' }).fill(`London ${word}`);
	await saving.getByRole('button', { name: 'Save view' }).click();
	await expect(heading).toHaveText(`London ${word}`);
	await expect(page).toHaveURL(new RegExp(`/explore/views/london-${word}$`));
	made.push((await (await request.get(`/api/v1/views/london-${word}`)).json()).id);
	await page.goto(`/explore/views/paris-${word}?q=other&edited=1`);
	await expect(heading).toHaveText(`Paris ${word}`);

	// Deleted, it can be brought back at once, or later from Recently deleted.
	await options(`Paris ${word}`).click();
	await page.getByRole('menuitem', { name: 'Delete' }).click();
	await expect(page).toHaveURL(/\/explore$/);
	await expect(list.getByRole('link', { name: `Paris ${word}` })).toHaveCount(0);
	await page.getByRole('button', { name: 'Undo' }).click();
	await expect(heading).toHaveText(`Paris ${word}`);
	await page.goto('/explore');
	await options(`Paris ${word}`).click();
	await page.getByRole('menuitem', { name: 'Delete' }).click();
	await expect(list.getByRole('link', { name: `Paris ${word}` })).toHaveCount(0);
	await page.goto('/library/recently-deleted');
	await page.getByRole('button', { name: /^Saved views/ }).click();
	await page.getByRole('button', { name: `Restore Paris ${word}` }).click();
	await expect(page.getByText(`Paris ${word} restored`)).toBeVisible();

	// And found by its name from anywhere.
	await page.keyboard.press('/');
	await page.keyboard.type(`Ridley Scott ${word}`);
	await page.getByRole('option', { name: `Around Ridley Scott ${word}` }).click();
	await expect(heading).toHaveText(`Around Ridley Scott ${word}`);

	for (const id of made) {
		expect((await request.delete(`/api/v1/views/${id}`)).status()).toBe(204);
		expect((await request.delete(`/api/v1/views/${id}/purge`)).status()).toBe(204);
	}
});
