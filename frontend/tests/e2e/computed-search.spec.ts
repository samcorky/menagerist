import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A worked-out field is filtered and sorted like the kind of value it gives (#132). */
test.describe.configure({ mode: 'serial' });

const { makeItemType, trackCollectionFromUrl, cleanUp } = ownedData();
const itemIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	await cleanUp(request);
});

const SCHEMA = {
	type: 'object',
	properties: {
		born: {
			title: 'Born',
			type: 'string',
			pattern: '^[0-9]{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12][0-9]|3[01]))?)?$',
			'x-menagerist': { kind: 'partialdate' }
		},
		age: {
			title: 'Age',
			'x-menagerist': {
				kind: 'computed',
				result: 'number',
				expression: {
					v: 1,
					expr: { op: 'call', fn: 'age', args: [{ op: 'field', key: 'born' }] }
				}
			}
		}
	}
};

/** People of 30, 40, 50 and one with no birthday; born on 1 January so the age is exact. */
async function seedPeople(request: APIRequestContext) {
	const type = await makeItemType(request, uniqueName('Person'));
	const saved = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { attributes_schema: SCHEMA }
	});
	expect(saved.ok(), await saved.text()).toBeTruthy();
	const suffix = uniqueName('x').replace(/\W+/g, '');
	const year = new Date().getFullYear();
	const people = [
		{ name: `Ada${suffix}`, age: 40 },
		{ name: `Bob${suffix}`, age: 30 },
		{ name: `Cy${suffix}`, age: 50 },
		{ name: `Dee${suffix}`, age: null }
	];
	for (const person of people) {
		const res = await request.post('/api/v1/nodes', {
			data: {
				name: person.name,
				type: type.slug,
				attributes: person.age === null ? {} : { born: `${year - person.age}-01-01` }
			}
		});
		expect(res.status(), await res.text()).toBe(201);
		itemIds.push(((await res.json()) as { id: string }).id);
	}
	return { type, names: people.map((p) => p.name) };
}

const dialogOf = (page: Page) => page.getByRole('dialog', { name: /New collection/ });

test('a smart collection filters on a worked-out age', async ({ page, request }) => {
	const { type, names } = await seedPeople(request);
	const [ada, bob, cy, dee] = names;

	await page.goto('/collections');
	await page.getByRole('button', { name: 'New collection' }).first().click();
	const dialog = dialogOf(page);
	await dialog.getByRole('radio', { name: 'Smart: matches conditions', exact: true }).check();
	await dialog.getByLabel('Name').fill(uniqueName('Forty and over'));

	await dialog.getByRole('combobox', { name: 'Condition 1, field' }).click();
	await page.getByPlaceholder('Search fields…').fill(`${type.label} Age`);
	await page.getByRole('option', { name: 'Age', exact: true }).click();
	await dialog.getByLabel('Condition 1, operator').selectOption({ label: 'is at least' });
	await dialog.getByLabel('Condition 1, value').fill('40');

	await expect(page.getByPlaceholder('Search fields…')).toHaveCount(0);
	const shots = process.env.SHOTS_DIR;
	if (shots) await page.screenshot({ path: `${shots}/search-desktop.png` });
	await dialog.getByRole('button', { name: 'Create collection' }).click();

	await page.waitForURL(/\/collections\/(?!$)[^/]+$/);
	trackCollectionFromUrl(page);
	await expect(page.getByRole('link', { name: new RegExp(ada) })).toBeVisible();
	await expect(page.getByRole('link', { name: new RegExp(cy) })).toBeVisible();
	await expect(page.getByRole('link', { name: new RegExp(bob) })).toHaveCount(0);
	// No birthday, so no age: it does not match "at least 40".
	await expect(page.getByRole('link', { name: new RegExp(dee) })).toHaveCount(0);
	// The age is worked out for the totals too: Ada is 40 and Cy 50.
	await expect(page.getByText('Average age')).toBeVisible();
	await expect(page.getByText('45', { exact: true })).toBeVisible();
	if (shots) {
		await page.screenshot({ path: `${shots}/collection-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/collection-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('a worked-out age orders a saved search, oldest first, with no age last', async ({
	request
}) => {
	const { type, names } = await seedPeople(request);
	const res = await request.post('/api/v1/nodes/search', {
		data: {
			query: {
				v: 1,
				where: { op: 'and', children: [{ kind: 'type', mode: 'any', in: [type.slug] }] },
				sort: [{ by: 'field', type: type.slug, key: 'age', dir: 'desc' }]
			}
		}
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	const found = ((await res.json()) as { items: { name: string }[] }).items.map((i) => i.name);
	expect(found).toEqual([names[2], names[0], names[1], names[3]]);
});

test('a worked-out age is averaged', async ({ request }) => {
	const { type } = await seedPeople(request);
	const res = await request.post('/api/v1/nodes/aggregate', {
		data: {
			query: {
				v: 1,
				where: {
					op: 'and',
					children: [
						{ kind: 'type', mode: 'any', in: [type.slug] },
						{ kind: 'field', type: type.slug, key: 'age', op: '>=', value: 40 }
					]
				}
			},
			measures: [{ fn: 'avg', type: type.slug, key: 'age' }]
		}
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	const body = (await res.json()) as { items: number; measures: { value: number }[] };
	expect(body.items).toBe(2);
	expect(body.measures[0].value).toBe(45);
});
