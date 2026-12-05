import { test, expect, type Locator } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/** A list row on a phone (#1118): a long item type name must not squeeze the item's name. */
test.describe.configure({ mode: 'default' });

const { makeItemType, makeItem, cleanUp } = ownedData();

test.afterEach(({ request }) => cleanUp(request));

async function expectReadableName(row: Locator) {
	const title = (await row.locator('[data-slot="item-title"]').boundingBox())!;
	const badge = (await row.getByTestId('item-type-badge').boundingBox())!;
	const box = (await row.boundingBox())!;
	expect(title.width).toBeGreaterThan(150);
	// The badge sits under the name, inside the row.
	expect(badge.y).toBeGreaterThanOrEqual(title.y + title.height);
	expect(badge.x + badge.width).toBeLessThanOrEqual(box.x + box.width);
}

// Each way the row broke: a middling name squeezed the item's name, a very long one ran out of the row.
const LABELS = {
	'a middling': () => `Royal member ${Date.now().toString(36).slice(-6)}`,
	'a very long': () => uniqueName('Member of the royal household and family')
};

for (const [kind, label] of Object.entries(LABELS)) {
	test(`${kind} item type name leaves the item name readable`, async ({
		page,
		request
	}, testInfo) => {
		test.setTimeout(120_000);
		const type = await makeItemType(request, label());
		const name = `Mary of Teck ${Date.now().toString(36)}`;
		await makeItem(request, name, type.slug);

		await page.goto(`/items?q=${encodeURIComponent(name)}`);
		await page.getByRole('button', { name: 'List view' }).click();
		const link = page.getByRole('link', { name: new RegExp(name) });
		await expect(link).toBeVisible();
		const shots = process.env.SHOTS_DIR;
		const shot = `${shots}/item-row-${kind.replaceAll(' ', '-')}`;
		if (shots) await page.screenshot({ path: `${shot}-${testInfo.project.name}.png` });
		await expectReadableName(link);

		await page.getByRole('button', { name: 'Select', exact: true }).click();
		const row = page.locator('[data-selectable-card]');
		await expect(row).toHaveCount(1);
		if (shots) await page.screenshot({ path: `${shot}-select-${testInfo.project.name}.png` });
		await expectReadableName(row);
	});
}
