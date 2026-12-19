import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A computed field is worked out by the server and shown on the item; nobody types it (#122). */

const BORN = {
	title: 'Born',
	type: 'string',
	pattern: '^[0-9]{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12][0-9]|3[01]))?)?$',
	'x-menagerist': { kind: 'partialdate' }
};
const AGE = {
	title: 'Age',
	'x-menagerist': {
		kind: 'computed',
		result: 'number',
		expression: {
			v: 1,
			expr: { op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] }
		}
	}
};

async function makePerson(
	request: import('@playwright/test').APIRequestContext,
	born: string | undefined
) {
	const typed = await request.post('/api/v1/node-types', {
		data: {
			label: uniqueName('Person'),
			slug: `person-${Date.now()}`,
			attributes_schema: { type: 'object', properties: { born: BORN, age: AGE } }
		}
	});
	expect(typed.status(), await typed.text()).toBe(201);
	const made = await request.post('/api/v1/nodes', {
		data: {
			name: uniqueName('Ada'),
			type: ((await typed.json()) as { slug: string }).slug,
			attributes: born ? { born } : {}
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	return (await made.json()) as { id: string };
}

test('an age is worked out from a birthday and shown on the item', async ({ page, request }) => {
	const year = new Date().getFullYear() - 40;
	const item = await makePerson(request, `${year}-01-01`);
	await page.goto(`/items/${item.id}`);

	const age = page.getByText('Age', { exact: true }).locator('xpath=..');
	await expect(age).toContainText('40');
	await expect(age).not.toContainText('approx.');

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/computed-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/computed-phone.png` });
	}
});

test('an age from a year alone says it is approximate', async ({ page, request }) => {
	const year = new Date().getFullYear() - 40;
	const item = await makePerson(request, String(year));
	await page.goto(`/items/${item.id}`);

	const age = page.getByText('Age', { exact: true }).locator('xpath=..');
	await expect(age).toContainText('(approx.)');

	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/computed-approximate.png` });
});

test('with no birthday there is no age, and the form has no row to type one in', async ({
	page,
	request
}) => {
	const item = await makePerson(request, undefined);
	await page.goto(`/items/${item.id}`);
	await expect(page.getByRole('button', { name: 'Edit', exact: true })).toBeVisible();
	await expect(page.getByText('Age', { exact: true })).toHaveCount(0);

	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await expect(page.getByText('Born', { exact: true })).toBeVisible();
	await expect(page.getByText('Age', { exact: true })).toHaveCount(0);
});

test('saving the item leaves the computed field defined and worked out', async ({
	page,
	request
}) => {
	const year = new Date().getFullYear() - 30;
	const item = await makePerson(request, `${year}-01-01`);
	await page.goto(`/items/${item.id}`);
	await page.getByRole('button', { name: 'Edit', exact: true }).click();
	await page.getByRole('button', { name: 'Save changes' }).click();

	const age = page.getByText('Age', { exact: true }).locator('xpath=..');
	await expect(age).toContainText('30');
	const stored = await request.get(`/api/v1/nodes/${item.id}`);
	expect(((await stored.json()) as { attributes: Record<string, unknown> }).attributes).toEqual({
		born: `${year}-01-01`
	});
});
