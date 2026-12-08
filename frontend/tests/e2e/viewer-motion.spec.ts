import { readFileSync } from 'node:fs';
import { test, expect, type APIRequestContext, type Page } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * The viewer's motion (design §22): it eases in and out, the details panel slides in, and a new
 * picture eases in from the side it came from. With reduced motion none of it moves. The
 * animations are short, so a recorder inside the page notes every frame in which an element is
 * away from rest, and the test reads what it saw afterwards rather than racing the animation.
 */
const { makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const picture = (name: string) => readFileSync(new URL(`./assets/${name}`, import.meta.url));

async function twoPictures(request: APIRequestContext) {
	const item = await makeItem(request, uniqueName('Motion'));
	for (const [name, asset] of [
		['front.jpg', 'cover-landscape.jpg'],
		['back.jpg', 'cover-portrait.jpg']
	]) {
		const res = await request.post('/api/v1/media/attachments', {
			multipart: {
				file: { name, mimeType: 'image/jpeg', buffer: picture(asset) },
				target_type: 'node',
				target_id: item.id
			}
		});
		expect(res.status(), await res.text()).toBeLessThan(300);
	}
	return item;
}

async function openViewer(page: Page, itemId: string) {
	await page.goto(`/items/${itemId}`);
	await page
		.getByRole('button', { name: /front\.jpg/ })
		.first()
		.click();
	const viewer = page.getByTestId('media-viewer');
	await expect(viewer).toBeVisible();
	// Let the opening ease finish, so what is recorded next is only the change under test.
	await viewer.evaluate((el) =>
		Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished))
	);
	return viewer;
}

/** From now, note whether the element was ever drawn away from rest, for a couple of seconds. */
async function record(page: Page, testId: string) {
	await page.evaluate((id) => {
		const w = window as unknown as {
			__away?: Record<string, boolean>;
			__run?: Record<string, number>;
		};
		const seen = (w.__away ??= {});
		const runs = (w.__run ??= {});
		// A new recording replaces the one before it, so an earlier one cannot add to this.
		const mine = (runs[id] = (runs[id] ?? 0) + 1);
		seen[id] = false;
		const start = performance.now();
		const frame = () => {
			if (runs[id] !== mine) return;
			const el = document.querySelector(`[data-testid="${id}"]`);
			if (el) {
				const style = getComputedStyle(el);
				const still =
					(style.transform === 'none' || style.transform === 'matrix(1, 0, 0, 1, 0, 0)') &&
					Number(style.opacity) === 1;
				if (!still) seen[id] = true;
			}
			if (performance.now() - start < 2000) requestAnimationFrame(frame);
		};
		requestAnimationFrame(frame);
	}, testId);
}

const wasAway = (page: Page, testId: string) =>
	page.evaluate(
		(id) => (window as unknown as { __away: Record<string, boolean> }).__away[id] === true,
		testId
	);

async function reopenDetails(page: Page) {
	const viewer = page.getByTestId('media-viewer');
	// On a wide screen the panel starts open: close it, then open it again to see it arrive.
	await viewer.getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('viewer-details')).toHaveCount(0);
}

test('the details panel slides in', async ({ page, request }) => {
	await page.setViewportSize({ width: 1280, height: 800 });
	const item = await twoPictures(request);
	await openViewer(page, item.id);
	await reopenDetails(page);

	await record(page, 'viewer-details');
	await page.getByTestId('media-viewer').getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('viewer-details')).toBeVisible();

	await expect.poll(() => wasAway(page, 'viewer-details')).toBe(true);
	// And it ends at rest, where it belongs.
	await expect(page.getByTestId('viewer-details')).toHaveCSS('opacity', '1');
	await expect
		.poll(() => page.getByTestId('viewer-details').evaluate((el) => el.getAnimations().length))
		.toBe(0);
});

test('with reduced motion the details panel is simply there', async ({ page, request }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await page.setViewportSize({ width: 1280, height: 800 });
	const item = await twoPictures(request);
	await openViewer(page, item.id);
	await reopenDetails(page);

	await record(page, 'viewer-details');
	await page.getByTestId('media-viewer').getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('viewer-details')).toBeVisible();
	await page.waitForTimeout(600);

	expect(await wasAway(page, 'viewer-details')).toBe(false);
});

test('a new picture eases in', async ({ page, request }) => {
	const item = await twoPictures(request);
	await openViewer(page, item.id);
	const name = page.getByTestId('media-viewer').getByTestId('viewer-name');
	const first = await name.textContent();

	await record(page, 'viewer-picture');
	await page.getByRole('button', { name: 'Next picture' }).click();
	await expect(name).not.toHaveText(first ?? '');

	await expect.poll(() => wasAway(page, 'viewer-picture')).toBe(true);
});

test('with reduced motion a new picture is simply there', async ({ page, request }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	const item = await twoPictures(request);
	await openViewer(page, item.id);
	const name = page.getByTestId('media-viewer').getByTestId('viewer-name');
	const first = await name.textContent();

	await record(page, 'viewer-picture');
	await page.getByRole('button', { name: 'Next picture' }).click();
	await expect(name).not.toHaveText(first ?? '');
	await page.waitForTimeout(600);

	expect(await wasAway(page, 'viewer-picture')).toBe(false);
});

test('closing the viewer fades it out before it goes', async ({ page, request }) => {
	const item = await twoPictures(request);
	const viewer = await openViewer(page, item.id);

	await record(page, 'media-viewer');
	await page.keyboard.press('Escape');
	await expect(viewer).toBeHidden();

	expect(await wasAway(page, 'media-viewer')).toBe(true);
});
