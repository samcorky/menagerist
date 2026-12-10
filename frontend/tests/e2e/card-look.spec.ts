import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * An item type chooses how its cards show a picture (#1214): cropped to fill the card or whole
 * inside it, and as a standard card or the picture alone with the name over it. A subtype follows
 * its parent; an item with no picture keeps the standard card.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

// A 60x90 (two by three) red PNG.
const RED = Buffer.from(
	'iVBORw0KGgoAAAANSUhEUgAAADwAAABaCAIAAABrM6JiAAAAb0lEQVR4nO3OQQnAQBAAsZVTEfXPyToP/ewUAhGQOe/zO7M+kA6TlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpCWlg6QlpYOkJaWDpj1wYf0BblduYnaL9ELAAAAAElFTkSuQmCC',
	'base64'
);

async function typeWith(
	request: import('@playwright/test').APIRequestContext,
	meta: Record<string, string>,
	parent?: string
) {
	const type = await makeItemType(request, uniqueName('Poster'));
	const patched = await request.patch(`/api/v1/node-types/${type.id}`, {
		data: { settings: meta, ...(parent ? { parent } : {}) }
	});
	expect(patched.ok(), await patched.text()).toBe(true);
	return type;
}

async function itemWithPicture(
	request: import('@playwright/test').APIRequestContext,
	slug: string,
	picture = true
) {
	const item = await makeItem(request, uniqueName('Card look'), slug);
	if (picture) {
		const up = await request.post('/api/v1/media/attachments', {
			multipart: {
				file: { name: 'a.png', mimeType: 'image/png', buffer: RED },
				target_type: 'node',
				target_id: item.id,
				attribute_key: 'cover'
			}
		});
		expect(up.ok(), await up.text()).toBe(true);
	}
	return item;
}

async function gridCard(page: import('@playwright/test').Page, name: string) {
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto('/items');
	await page.getByRole('button', { name: /grid/i }).first().click();
	return page.getByRole('link', { name }).first();
}

test('a picture-only type shows the name over the picture on hover', async ({ page, request }) => {
	const type = await typeWith(request, { card_style: 'picture' });
	const item = await itemWithPicture(request, type.slug);
	const card = await gridCard(page, item.name);
	await expect(card.locator('[data-card-style="picture"]')).toBeVisible();
	const name = card.getByTestId('card-picture-name');
	await expect(name).toHaveCSS('opacity', '0');
	await card.hover();
	await expect(name).toHaveCSS('opacity', '1');
});

test('an item with no picture keeps the standard card, and so does a standard type', async ({
	page,
	request
}) => {
	const type = await typeWith(request, { card_style: 'picture' });
	const bare = await itemWithPicture(request, type.slug, false);
	const plain = await typeWith(request, {});
	const pictured = await itemWithPicture(request, plain.slug);
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto('/items');
	await page.getByRole('button', { name: /grid/i }).first().click();
	await expect(
		page.getByRole('link', { name: bare.name }).first().locator('[data-card-style="standard"]')
	).toBeVisible();
	await expect(
		page.getByRole('link', { name: pictured.name }).first().locator('[data-card-style="standard"]')
	).toBeVisible();
});

test('a type can show the whole picture, and a subtype follows its parent', async ({
	page,
	request
}) => {
	const parent = await typeWith(request, { card_fit: 'fit' });
	const child = await typeWith(request, {}, parent.slug);
	const own = await itemWithPicture(request, parent.slug);
	const inherited = await itemWithPicture(request, child.slug);
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto('/items');
	await page.getByRole('button', { name: /grid/i }).first().click();
	for (const item of [own, inherited]) {
		await expect(
			page.getByRole('link', { name: item.name }).first().locator('img[src$="/thumbnail"]')
		).toHaveCSS('object-fit', 'contain');
	}
});

test('the type editor sets both, stored only when they differ from the default', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Poster'));
	await page.goto('/library/item-types');
	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	await dialog.getByLabel('Card style').selectOption('picture');
	await dialog.getByLabel('Card pictures').selectOption('fit');
	await dialog.getByRole('button', { name: /^Save/ }).click();
	await expect(dialog).toBeHidden();

	const saved = (await (await request.get(`/api/v1/node-types/${type.id}`)).json()) as {
		settings: Record<string, unknown>;
	};
	expect(saved.settings).toMatchObject({
		card_style: 'picture',
		card_fit: 'fit'
	});
});

test('the type editor can ask the one-click fill to keep a source picture as the cover', async ({
	page,
	request
}) => {
	const type = await makeItemType(request, uniqueName('Book'));
	await page.goto('/library/item-types');
	await page
		.getByRole('listitem')
		.filter({ hasText: type.label })
		.getByRole('button', { name: 'Edit item type' })
		.click();
	const dialog = page.getByRole('dialog');
	const box = dialog.getByRole('checkbox', { name: /Keep a source's picture when filling in/ });
	await expect(box).not.toBeChecked();
	await box.click();
	await dialog.getByRole('button', { name: /^Save/ }).click();
	await expect(dialog).toBeHidden();

	const saved = (await (await request.get(`/api/v1/node-types/${type.id}`)).json()) as {
		settings: { enrich_pictures: boolean | null };
		effective_settings: { enrich_pictures: boolean };
	};
	expect(saved.settings.enrich_pictures).toBe(true);
	expect(saved.effective_settings.enrich_pictures).toBe(true);
});

test('a type that shows whole pictures does so for a picture a source offers too', async ({
	page,
	request
}) => {
	const type = await typeWith(request, { card_fit: 'fit' });
	const item = await makeItem(request, uniqueName('Whole live'), type.slug);
	await page.route('**/api/v1/enrichment/providers/tmdb/images/poster.jpg', (route) =>
		route.fulfill({ body: RED, contentType: 'image/png' })
	);
	await page.route(/\/api\/v1\/nodes\?/, async (route) => {
		const response = await route.fetch();
		const items = (await response.json()) as { id: string }[];
		await route.fulfill({
			response,
			json: items.map((found) =>
				found.id === item.id
					? {
							...found,
							source_picture: {
								provider: 'tmdb',
								ref: 'poster.jpg',
								url: '/api/v1/enrichment/providers/tmdb/images/poster.jpg'
							}
						}
					: found
			)
		});
	});
	await page.setViewportSize({ width: 1280, height: 900 });
	await page.goto('/items');
	await page.getByRole('button', { name: /grid/i }).first().click();

	const picture = page
		.getByRole('link', { name: item.name })
		.first()
		.locator('img[src$="/images/poster.jpg"]');
	await expect(picture).toBeVisible();
	await expect(picture).toHaveCSS('object-fit', 'contain');
});

for (const settings of <Record<string, string>[]>[
	{ card_fit: 'fill' },
	{ card_fit: 'fit' },
	{ card_fit: 'fit', card_style: 'picture' }
]) {
	// The picture is taller in shape than the space, so one left at its own height would be cut off.
	test(`the picture keeps within its space: ${Object.values(settings).join(', ')}`, async ({
		page,
		request
	}) => {
		const type = await typeWith(request, settings);
		const item = await itemWithPicture(request, type.slug);
		const card = await gridCard(page, item.name);
		const picture = card.locator('img').first();
		await expect(picture).toHaveCSS('opacity', '1');
		const space = await card.locator('[data-cover-hero]').boundingBox();
		const shown = await picture.boundingBox();
		expect(Math.abs(shown!.height - space!.height)).toBeLessThan(1);
		expect(Math.abs(shown!.width - space!.width)).toBeLessThan(1);
	});
}
