import { afterEach, describe, expect, it, vi } from 'vitest';
import type { RunSummaryResponse } from '$lib/api/client';
import { mainDestinations } from '$lib/manage-nav';
import { preferences } from '$lib/preferences.svelte';
import { isNewSince, sourcesWaiting, waitingIn } from '$lib/sources-waiting.svelte';

const run = (over: Partial<RunSummaryResponse>) =>
	({
		to_review: 0,
		to_fill: 0,
		undone_at: null,
		created_at: '2026-12-18T08:00:00Z',
		started_at: null,
		finished_at: null,
		...over
	}) as RunSummaryResponse;

afterEach(() => {
	sourcesWaiting.set([]);
	vi.restoreAllMocks();
});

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
	const seenAt = (value: string | undefined) =>
		vi.spyOn(preferences, 'value').mockReturnValue(value);

	it('is zero while nothing is waiting', () => {
		expect(badge()).toBe(0);
	});

	it('totals what every run leaves, and the badge counts what is new', () => {
		seenAt(undefined);
		sourcesWaiting.set([
			run({ to_review: 1 }),
			run({ to_fill: 2 }),
			run({ to_review: 4, undone_at: '2026-12-18T09:00:00Z' })
		]);
		expect(sourcesWaiting.count).toBe(3);
		expect(badge()).toBe(3);
	});

	it('leaves out what came before the page was last opened', () => {
		seenAt('2026-12-18T10:00:00Z');
		sourcesWaiting.set([
			run({ to_review: 1, finished_at: '2026-12-18T09:00:00Z' }),
			run({ to_fill: 2, finished_at: '2026-12-18T11:00:00Z' })
		]);
		expect(sourcesWaiting.count).toBe(3);
		expect(badge()).toBe(2);
	});

	it('is saved as now when the page is opened', async () => {
		const save = vi.spyOn(preferences, 'save').mockResolvedValue({ ok: true });
		await sourcesWaiting.markSeen();
		expect(save).toHaveBeenCalledWith('enrichment.waiting_seen_at', expect.any(String));
	});
});

describe('isNewSince', () => {
	it('is new when never opened, or when the page has no readable time', () => {
		expect(isNewSince(run({}), '')).toBe(true);
		expect(isNewSince(run({}), 'nonsense')).toBe(true);
	});

	it('goes by when a run ended, else started, else was made', () => {
		const seen = '2026-12-18T10:00:00Z';
		expect(isNewSince(run({ finished_at: '2026-12-18T11:00:00Z' }), seen)).toBe(true);
		expect(isNewSince(run({ started_at: '2026-12-18T09:00:00Z' }), seen)).toBe(false);
		expect(isNewSince(run({ created_at: '2026-12-18T12:00:00Z' }), seen)).toBe(true);
	});
});
