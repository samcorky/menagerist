import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A catalogue entry can ship smart collections alongside its types. Loans is one: a Lent to
 * connection with dates, and collections of what is out and what is overdue, built from rules
 * on the connection's own fields rather than anything loan-specific.
 */
const { makeItem, cleanUp } = ownedData();
const COLLECTIONS = ['Out on loan', 'Overdue loans'];

let hadPerson = false;

type Named = { id: string; slug?: string; name?: string };

async function list(request: APIRequestContext, path: string): Promise<Named[]> {
	const res = await request.get(path);
	expect(res.status(), await res.text()).toBe(200);
	return (await res.json()) as Named[];
}

async function personType(request: APIRequestContext): Promise<Named | undefined> {
	return (await list(request, '/api/v1/node-types?limit=100')).find((t) => t.slug === 'person');
}

/** Removes what installing Loans made, keeping a Person type that was there before. */
async function removeLoans(request: APIRequestContext) {
	await cleanUp(request);
	for (const name of COLLECTIONS) {
		const found = await list(request, `/api/v1/collections?q=${encodeURIComponent(name)}`);
		for (const c of found.filter((c) => c.name === name)) {
			await request.delete(`/api/v1/collections/${c.id}`);
		}
	}
	const lent = (await list(request, '/api/v1/edge-types?limit=100')).find(
		(t) => t.slug === 'lent-to'
	);
	if (lent) await request.delete(`/api/v1/edge-types/${lent.id}`);
	const person = await personType(request);
	if (person && !hadPerson) await request.delete(`/api/v1/node-types/${person.id}`);
}

test.beforeEach(async ({ request }) => {
	hadPerson = (await personType(request)) !== undefined;
});
test.afterEach(async ({ request }) => removeLoans(request));

function isoDay(offset: number): string {
	const day = new Date();
	day.setDate(day.getDate() + offset);
	return day.toISOString().slice(0, 10);
}

async function lend(
	request: APIRequestContext,
	item: string,
	to: string,
	attributes: Record<string, string>
) {
	const res = await request.post('/api/v1/edges', {
		data: { source_id: item, target_id: to, type: 'lent-to', attributes }
	});
	expect(res.status(), await res.text()).toBe(201);
}

async function openCollection(page: Page, request: APIRequestContext, name: string) {
	const found = await list(request, `/api/v1/collections?q=${encodeURIComponent(name)}`);
	const collection = found.find((c) => c.name === name);
	expect(collection, `${name} was installed`).toBeDefined();
	await page.goto(`/collections/${collection!.id}`);
	await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
}

test('installing Loans from the catalogue adds its connection type and two collections', async ({
	page
}) => {
	await page.goto('/library/saved-fields');
	await page.getByRole('button', { name: 'Install from catalogue' }).click();
	const dialog = page.getByRole('dialog', { name: 'Install from catalogue' });
	await dialog.getByRole('button', { name: 'Install Loans' }).click();

	// The preview lists the collections with the rest.
	for (const name of COLLECTIONS) await expect(dialog.getByText(name)).toBeVisible();
	if (process.env.SHOTS_DIR) {
		await dialog.screenshot({ path: `${process.env.SHOTS_DIR}/loans-preview.png` });
	}
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();

	await expect(page.getByText(/Added .*1 connection type, 2 collections/)).toBeVisible();
	await expect(dialog.getByRole('button', { name: 'Install Loans' })).toHaveCount(0);
});

test('the collections hold what is out, and what is overdue', async ({ page, request }) => {
	const put = await request.put('/api/v1/catalogue/loans/installation');
	expect(put.status(), await put.text()).toBe(200);
	const friend = await makeItem(request, uniqueName('Sam'), 'person');
	const late = await makeItem(request, uniqueName('Late book'));
	const out = await makeItem(request, uniqueName('Lent book'));
	const back = await makeItem(request, uniqueName('Returned book'));
	await lend(request, late.id, friend.id, { lent_on: isoDay(-30), due_on: isoDay(-2) });
	await lend(request, out.id, friend.id, { lent_on: isoDay(-3), due_on: isoDay(10) });
	await lend(request, back.id, friend.id, {
		lent_on: isoDay(-30),
		due_on: isoDay(-10),
		returned_on: isoDay(-12)
	});

	await openCollection(page, request, 'Out on loan');
	await expect(page.getByText(late.name)).toBeVisible();
	await expect(page.getByText(out.name)).toBeVisible();
	await expect(page.getByText(back.name)).toHaveCount(0);
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/loans-out-desktop.png` });
	}

	await openCollection(page, request, 'Overdue loans');
	await expect(page.getByText(late.name)).toBeVisible();
	await expect(page.getByText(out.name)).toHaveCount(0);
	await expect(page.getByText(back.name)).toHaveCount(0);
	if (process.env.SHOTS_DIR) {
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/loans-overdue-desktop.png` });
		await page.setViewportSize({ width: 390, height: 844 });
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/loans-overdue-phone.png` });
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto(`/items/${late.id}`);
		const connection = page.getByText('Lent to').first();
		await connection.scrollIntoViewIfNeeded();
		await expect(connection).toBeVisible();
		await page.screenshot({ path: `${process.env.SHOTS_DIR}/loans-item-desktop.png` });
	}
});
