import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A progress field reads two number fields as "14 of 20" with a bar (#346). */

const itemIds: string[] = [];
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

async function makeItem(
	request: import('@playwright/test').APIRequestContext,
	name: string,
	type: string,
	attributes: object = {}
) {
	const res = await request.post('/api/v1/nodes', { data: { name, type, attributes } });
	expect(res.status(), await res.text()).toBe(201);
	const id = ((await res.json()) as { id: string }).id;
	itemIds.push(id);
	return id;
}

test('a progress field over two numbers reads as "14 of 20"', async ({ page, request }) => {
	const label = uniqueName('Run');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(label);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Planned');
	await form.getByLabel('Field type').last().selectOption('number');
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Done');
	await form.getByLabel('Field type').last().selectOption('number');
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('How far');
	await form.getByLabel('Field type').last().selectOption('progress');
	await form.getByLabel('How far: done').selectOption({ label: 'Done' });
	await form.getByLabel('How far: out of').selectOption({ label: 'Planned' });
	// The two figures need not show beside the bar.
	for (const index of [0, 1]) {
		await form.getByRole('button', { name: 'More field actions' }).nth(index).click();
		await page.getByRole('menuitemcheckbox', { name: 'Hide on the item page' }).click();
		await page.keyboard.press('Escape');
		await expect(page.getByRole('menu')).toBeHidden();
	}

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await form.getByLabel('How far: out of').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/editor-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await form.getByLabel('How far: out of').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/editor-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();

	const types = await request.get('/api/v1/node-types?limit=100');
	const type = ((await types.json()) as { slug: string; label: string }[]).find(
		(t) => t.label === label
	);
	expect(type).toBeDefined();
	const item = await makeItem(request, uniqueName('Marathon plan'), type!.slug, {
		planned: 20,
		done: 14
	});

	await page.goto(`/items/${item}`);
	const far = page.getByText('How far', { exact: true }).locator('xpath=..');
	await expect(far).toContainText('14 of 20');
	await expect(far.getByRole('progressbar', { name: 'How far: 14 of 20' })).toBeVisible();
	// The two figures are left off the page, though the bar still reads them.
	await expect(page.getByText('Planned', { exact: true })).toHaveCount(0);
	await expect(page.getByText('Done', { exact: true })).toHaveCount(0);
	if (shots) {
		await page.screenshot({ path: `${shots}/item-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await far.scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/item-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('a worked-out count reads against a total, and past it fills the bar', async ({
	page,
	request
}) => {
	const relationship = uniqueName('Part of');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug: relationship.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label: relationship,
			reverse_label: 'Includes',
			directional: true
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const edgeType = (await made.json()) as { id: string; slug: string };
	edgeTypeIds.push(edgeType.id);

	const label = uniqueName('Series');
	const created = await request.post('/api/v1/node-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			attributes_schema: {
				type: 'object',
				properties: {
					expected: { title: 'Expected', type: 'number' },
					members: {
						title: 'Members',
						'x-menagerist': {
							kind: 'computed',
							result: 'number',
							expression: {
								v: 1,
								expr: {
									op: 'related',
									fn: 'count',
									relationship: edgeType.slug,
									direction: 'in'
								}
							}
						}
					},
					how_far: {
						title: 'How far',
						type: 'null',
						'x-menagerist': { kind: 'progress', done: 'members', total: 'expected' }
					}
				}
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const slug = ((await created.json()) as { slug: string }).slug;

	const series = await makeItem(request, uniqueName('Discworld'), slug, { expected: 3 });
	for (let i = 0; i < 2; i++) {
		const member = await makeItem(request, uniqueName('Volume'), slug);
		const res = await request.post('/api/v1/edges', {
			data: { source_id: member, target_id: series, type: edgeType.slug }
		});
		expect(res.status(), await res.text()).toBe(201);
	}
	await page.goto(`/items/${series}`);
	await expect(page.getByText('How far', { exact: true }).locator('xpath=..')).toContainText(
		'2 of 3'
	);

	// More than expected: the figures say so and the bar is full.
	const extra = await makeItem(request, uniqueName('Volume'), slug);
	await request.post('/api/v1/edges', {
		data: { source_id: extra, target_id: series, type: edgeType.slug }
	});
	const fourth = await makeItem(request, uniqueName('Volume'), slug);
	await request.post('/api/v1/edges', {
		data: { source_id: fourth, target_id: series, type: edgeType.slug }
	});
	await page.reload();
	const members = page.getByText('How far', { exact: true }).locator('xpath=..');
	await expect(members).toContainText('4 of 3');
	await expect(members.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
});

test('a progress field can be a card highlight when its figures are stored', async ({
	page,
	request
}) => {
	const label = uniqueName('Collection');
	const created = await request.post('/api/v1/node-types', {
		data: {
			slug: label.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label,
			attributes_schema: {
				type: 'object',
				properties: {
					owned: { title: 'Owned', type: 'number' },
					members: { title: 'Members', type: 'number' },
					have: {
						title: 'Have',
						type: 'null',
						'x-menagerist': { kind: 'progress', done: 'owned', total: 'members' }
					}
				},
				'x-menagerist': { version: 1, highlights: { card: [{ key: 'have' }] } }
			}
		}
	});
	expect(created.status(), await created.text()).toBe(201);
	const slug = ((await created.json()) as { slug: string }).slug;
	const name = uniqueName('Stamps');
	await makeItem(request, name, slug, { owned: 14, members: 20 });

	await page.goto(`/items?q=${encodeURIComponent(name)}`);
	await expect(page.getByText('14 of 20')).toBeVisible();
	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await page.screenshot({ path: `${shots}/card-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/card-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});
