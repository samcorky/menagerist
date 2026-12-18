import { afterEach, describe, expect, it } from 'vitest';
import type { RunSummaryResponse } from '$lib/api/client';
import { mainDestinations } from '$lib/manage-nav';
import { sourcesWaiting, waitingIn } from '$lib/sources-waiting.svelte';

const run = (over: Partial<RunSummaryResponse>) =>
	({ to_review: 0, to_fill: 0, undone_at: null, ...over }) as RunSummaryResponse;

afterEach(() => sourcesWaiting.set([]));

describe('waitingIn', () => {
	it('adds the matches to confirm and the details to fill in', () => {
		expect(waitingIn(run({ to_review: 2, to_fill: 3 }))).toBe(5);
	});

	it('counts nothing for a run that was undone', () => {
		expect(waitingIn(run({ to_review: 2, undone_at: '2026-12-18T10:00:00Z' }))).toBe(0);
	});
});

describe('the Sources badge', () => {
	const badge = () => mainDestinations.find((item) => item.href === '/sources')!.badge!();

	it('is zero while nothing is waiting', () => {
		expect(badge()).toBe(0);
	});

	it('totals what every run leaves', () => {
		sourcesWaiting.set([
			run({ to_review: 1 }),
			run({ to_fill: 2 }),
			run({ to_review: 4, undone_at: 'x' })
		]);
		expect(sourcesWaiting.count).toBe(3);
		expect(badge()).toBe(3);
	});
});
