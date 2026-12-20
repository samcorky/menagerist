import { test, expect } from './fixtures';
import { uniqueName } from './helpers';

/** A field that counts the items connected to this one, built by choosing (#130). */

const itemIds: string[] = [];
const edgeTypeIds: string[] = [];

test.afterEach(async ({ request }) => {
	for (const id of itemIds.splice(0)) await request.delete(`/api/v1/nodes/${id}`);
	for (const id of edgeTypeIds.splice(0)) await request.delete(`/api/v1/edge-types/${id}`);
});

test('signatures on a poster are counted from its connections', async ({ page, request }) => {
	const relationship = uniqueName('Signed');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug: relationship.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label: relationship,
			reverse_label: 'Signed by',
			directional: true
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const edgeType = (await made.json()) as { id: string; slug: string };
	edgeTypeIds.push(edgeType.id);

	const label = uniqueName('Poster');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(label);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Signatures');
	await form.getByLabel('Field type').last().selectOption('computed');

	await form.getByLabel('Work out: calculation').selectOption('related.count');
	await form.getByLabel('Work out: connection type').selectOption({ label: relationship });
	await form.getByLabel('Work out: direction').selectOption({ label: 'coming in to this item' });
	await expect(
		form.getByText(
			`Works out the number of ${relationship} connections of this item, coming in to this item, which is a number.`
		)
	).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await form.getByText('Works out the number of').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/builder-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await form.getByLabel('Work out: calculation').scrollIntoViewIfNeeded();
		await page.mouse.wheel(0, 120);
		await page.screenshot({ path: `${shots}/builder-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();

	const types = await request.get('/api/v1/node-types?limit=100');
	const type = ((await types.json()) as { slug: string; label: string }[]).find(
		(t) => t.label === label
	);
	expect(type).toBeDefined();
	const item = async (name: string, slug?: string) => {
		const res = await request.post('/api/v1/nodes', { data: { name, type: slug } });
		expect(res.status(), await res.text()).toBe(201);
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const poster = await item(uniqueName('Moon landing'), type!.slug);
	const signers = [await item(uniqueName('Ada')), await item(uniqueName('Bob'))];
	for (const signer of signers) {
		const res = await request.post('/api/v1/edges', {
			data: { source_id: signer, target_id: poster, type: edgeType.slug }
		});
		expect(res.status(), await res.text()).toBe(201);
	}

	await page.goto(`/items/${poster}`);
	const signatures = page.getByText('Signatures', { exact: true }).locator('xpath=..');
	await expect(signatures).toContainText('2');
	if (shots) {
		await page.screenshot({ path: `${shots}/item-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await page.screenshot({ path: `${shots}/item-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
});

test('the average rating of the people who signed is read off the signers', async ({
	page,
	request
}) => {
	const relationship = uniqueName('Backed by');
	const made = await request.post('/api/v1/edge-types', {
		data: {
			slug: relationship.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label: relationship,
			reverse_label: 'Backs',
			directional: true
		}
	});
	expect(made.status(), await made.text()).toBe(201);
	const edgeType = (await made.json()) as { id: string; slug: string };
	edgeTypeIds.push(edgeType.id);

	const signerLabel = uniqueName('Signer');
	const signerType = await request.post('/api/v1/node-types', {
		data: {
			slug: signerLabel.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
			label: signerLabel,
			attributes_schema: {
				type: 'object',
				properties: { trust: { title: 'Trust', type: 'number' } }
			}
		}
	});
	expect(signerType.status(), await signerType.text()).toBe(201);
	const signerSlug = ((await signerType.json()) as { slug: string }).slug;

	const label = uniqueName('Petition');
	await page.goto('/library/item-types');
	await page.getByRole('button', { name: 'New item type', exact: true }).click();
	const form = page
		.locator('form')
		.filter({ has: page.getByRole('button', { name: 'Add item type' }) });
	await form.getByLabel('Name').fill(label);
	await form.getByRole('button', { name: 'Add field', exact: true }).click();
	await form.getByLabel('Field label').last().fill('Average trust');
	await form.getByLabel('Field type').last().selectOption('computed');
	await form.getByLabel('Work out: calculation').selectOption('related.avg');
	await form.getByLabel('Work out: connection type').selectOption({ label: relationship });
	await form.getByLabel('Work out: direction').selectOption({ label: 'coming in to this item' });
	await form
		.getByLabel('Work out: field to read')
		.selectOption({ label: `Trust (${signerLabel})` });
	await expect(
		form.getByText(
			`Works out the average of Trust (${signerLabel}) on the items at the other end of ${relationship} connections of this item, coming in to this item, which is a number.`
		)
	).toBeVisible();

	const shots = process.env.SHOTS_DIR;
	if (shots) {
		await form.getByText('Works out the average of').scrollIntoViewIfNeeded();
		await page.screenshot({ path: `${shots}/reads-desktop.png` });
		await page.setViewportSize({ width: 390, height: 800 });
		await form.getByLabel('Work out: calculation').scrollIntoViewIfNeeded();
		await page.mouse.wheel(0, 120);
		await page.screenshot({ path: `${shots}/reads-phone.png` });
		await page.setViewportSize({ width: 1280, height: 720 });
	}
	await form.getByRole('button', { name: 'Add item type' }).click();
	await expect(page.getByText('Item type created')).toBeVisible();

	const types = await request.get('/api/v1/node-types?limit=100');
	const type = ((await types.json()) as { slug: string; label: string }[]).find(
		(t) => t.label === label
	);
	expect(type).toBeDefined();
	const item = async (name: string, slug: string, attributes: object = {}) => {
		const res = await request.post('/api/v1/nodes', { data: { name, type: slug, attributes } });
		expect(res.status(), await res.text()).toBe(201);
		const id = ((await res.json()) as { id: string }).id;
		itemIds.push(id);
		return id;
	};
	const petition = await item(uniqueName('Save the library'), type!.slug);
	for (const trust of [5, 3]) {
		const signer = await item(uniqueName('Signer'), signerSlug, { trust });
		const res = await request.post('/api/v1/edges', {
			data: { source_id: signer, target_id: petition, type: edgeType.slug }
		});
		expect(res.status(), await res.text()).toBe(201);
	}

	await page.goto(`/items/${petition}`);
	const average = page.getByText('Average trust', { exact: true }).locator('xpath=..');
	await expect(average).toContainText('4');
});
