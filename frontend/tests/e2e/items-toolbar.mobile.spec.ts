import { test, expect, type Locator } from './fixtures';
import { exampleData, install } from './examples-helpers';

/** The Items filter row on a phone (#1118): controls that do not fit wrap, never overlap. */
test.describe.configure({ mode: 'serial' });

const { cleanUp } = exampleData();

test.afterEach(({ request }) => cleanUp(request));

type Box = { x: number; y: number; width: number; height: number };

const overlap = (a: Box, b: Box) =>
	a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

const boxes = (controls: Locator[]) =>
	Promise.all(controls.map(async (control) => (await control.boundingBox())!));

test('the filter row wraps once there is an examples filter too', async ({ page }, testInfo) => {
	test.setTimeout(240_000);
	await install(page, /^Royal/);
	for (const width of [360, 320]) {
		await page.setViewportSize({ width, height: 740 });
		await page.goto('/items');
		const sort = page.getByLabel('Sort by');
		const controls = [
			page.getByRole('button', { name: 'Filters' }),
			sort,
			page.getByLabel('Examples', { exact: true }),
			page.getByRole('button', { name: 'Select', exact: true })
		];
		for (const control of controls) await expect(control).toBeVisible();
		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await page.screenshot({ path: `${shots}/toolbar-${width}-${testInfo.project.name}.png` });
		}
		const found = await boxes(controls);
		// Wide enough to read what the list is sorted by, and which examples it shows.
		expect(found[2].width, `examples at ${width}px`).toBeGreaterThanOrEqual(176);
		expect(found[1].width, `sort at ${width}px`).toBeGreaterThanOrEqual(144);
		found.forEach((a, i) => {
			expect(a.x + a.width).toBeLessThanOrEqual(width);
			found.slice(i + 1).forEach((b, j) => {
				expect(overlap(a, b), `controls ${i} and ${i + 1 + j} at ${width}px`).toBe(false);
			});
		});
	}
});
