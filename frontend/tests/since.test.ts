import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { getVersion, summariseItemChanges, listCollectionFindings, store, prefs, waiting } =
	vi.hoisted(() => ({
		getVersion: vi.fn(),
		summariseItemChanges: vi.fn(),
		listCollectionFindings: vi.fn(),
		store: {
			lists: {} as Record<string, { at: string; value: Record<string, string> }[]>,
			remember: vi.fn(),
			entries(list: string) {
				return this.lists[list] ?? [];
			}
		},
		prefs: { on: true },
		waiting: { count: 0, load: vi.fn(() => Promise.resolve()) }
	}));
vi.mock('$lib/api/client', () => ({ getVersion, summariseItemChanges, listCollectionFindings }));
vi.mock('$lib/memory.svelte', () => ({ memory: store }));
vi.mock('$lib/preferences.svelte', () => ({
	preferences: { value: () => prefs.on }
}));
vi.mock('$lib/sources-waiting.svelte', () => ({ sourcesWaiting: waiting }));

import { sinceSummary } from '../src/lib/since.svelte';

const NOW = Date.parse('2026-12-20T12:00:00Z');
const hoursAgo = (h: number) => new Date(NOW - h * 3600_000).toISOString();
const here = (h: number) => ({ 'home.last_here': [{ at: hoursAgo(h), value: {} }] });

const listeners: (() => void)[] = [];
const doc = { visibilityState: 'visible', addEventListener: vi.fn(), removeEventListener: vi.fn() };

beforeEach(() => {
	doc.visibilityState = 'visible';
	doc.addEventListener.mockImplementation((_: string, fn: () => void) => listeners.push(fn));
	vi.stubGlobal('document', doc);
	vi.useFakeTimers();
	vi.setSystemTime(NOW);
	store.lists = {};
	store.remember.mockClear();
	prefs.on = true;
	waiting.count = 0;
	getVersion.mockResolvedValue({ data: { current_version: '1.1.0' } });
	summariseItemChanges.mockResolvedValue({ data: [] });
	listCollectionFindings.mockResolvedValue({ data: [] });
	store.lists['home.version_seen'] = [{ at: hoursAgo(50), value: { version: '1.1.0' } }];
});
afterEach(() => {
	sinceSummary.reset();
	listeners.length = 0;
	vi.unstubAllGlobals();
	vi.useRealTimers();
});

const remembered = (list: string) => store.remember.mock.calls.filter((c) => c[0] === list);

describe('since you were last here', () => {
	it('says nothing the first time, and notes that the person is here', async () => {
		store.lists = {};
		await sinceSummary.begin(Promise.resolve());

		expect(sinceSummary.lines).toEqual([]);
		expect(remembered('home.last_here')).toHaveLength(1);
		expect(summariseItemChanges).not.toHaveBeenCalled();
	});

	it('says nothing after a short absence', async () => {
		store.lists = { ...store.lists, ...here(2) };
		await sinceSummary.begin(Promise.resolve());

		expect(sinceSummary.lines).toEqual([]);
		expect(summariseItemChanges).not.toHaveBeenCalled();
	});

	it('counts what changed since the last visit after a long absence, and keeps the time still', async () => {
		store.lists = { ...store.lists, ...here(9) };
		summariseItemChanges.mockResolvedValue({
			data: [{ action: 'updated', cause: 'enrichment', via_token: false, items: 12 }]
		});
		waiting.count = 3;
		// One found while away, one found before and merely refreshed since.
		listCollectionFindings.mockResolvedValue({
			data: [
				{ created_at: hoursAgo(2), updated_at: hoursAgo(2) },
				{ created_at: hoursAgo(20), updated_at: hoursAgo(1) }
			]
		});

		await sinceSummary.begin(Promise.resolve());

		expect(summariseItemChanges).toHaveBeenCalledWith({ query: { since: hoursAgo(9) } });
		expect(sinceSummary.lines.map((l) => l.text)).toEqual([
			'12 items enriched',
			'3 items waiting for you to look at',
			'1 new finding in your collection'
		]);
		expect(remembered('home.last_here')).toHaveLength(0);
	});

	it('starts from the later of the last visit and the last dismissal', async () => {
		store.lists = {
			...store.lists,
			...here(20),
			'home.summary_dismissed': [{ at: hoursAgo(8), value: {} }]
		};
		await sinceSummary.begin(Promise.resolve());

		expect(summariseItemChanges).toHaveBeenCalledWith({ query: { since: hoursAgo(8) } });
		expect(sinceSummary.lines).toEqual([]);
		expect(remembered('home.last_here')).toHaveLength(1);
	});

	it('tells of a new version even without a long absence', async () => {
		store.lists = { ...store.lists, ...here(1) };
		store.lists['home.version_seen'] = [{ at: hoursAgo(50), value: { version: '1.0.0' } }];

		await sinceSummary.begin(Promise.resolve());

		expect(sinceSummary.lines.map((l) => l.text)).toEqual(['Updated to version 1.1.0']);
	});

	it('says nothing at all when the person has turned it off, but still notes the version', async () => {
		prefs.on = false;
		store.lists = { ...store.lists, ...here(30) };
		store.lists['home.version_seen'] = [{ at: hoursAgo(50), value: { version: '1.0.0' } }];

		await sinceSummary.begin(Promise.resolve());

		expect(sinceSummary.lines).toEqual([]);
		expect(summariseItemChanges).not.toHaveBeenCalled();
		expect(remembered('home.version_seen')[0][2]).toEqual({ version: '1.1.0' });
	});

	it('is dismissed for good, noting the version and that the person is here', async () => {
		store.lists = { ...store.lists, ...here(9) };
		store.lists['home.version_seen'] = [{ at: hoursAgo(50), value: { version: '1.0.0' } }];
		await sinceSummary.begin(Promise.resolve());
		expect(sinceSummary.lines).toHaveLength(1);

		sinceSummary.dismiss();

		expect(sinceSummary.lines).toEqual([]);
		expect(remembered('home.summary_dismissed')).toHaveLength(1);
		expect(remembered('home.version_seen')[0][2]).toEqual({ version: '1.1.0' });
		expect(remembered('home.last_here')).toHaveLength(1);
	});

	it('renews the time while the app is in use, but not more than every ten minutes', async () => {
		store.lists = { ...store.lists, ...here(1) };
		await sinceSummary.begin(Promise.resolve());
		store.remember.mockClear();

		await vi.advanceTimersByTimeAsync(10 * 60_000);
		expect(remembered('home.last_here')).toHaveLength(1);

		store.lists['home.last_here'] = [{ at: new Date().toISOString(), value: {} }];
		store.remember.mockClear();
		doc.visibilityState = 'hidden';
		for (const fn of listeners) fn();
		expect(remembered('home.last_here')).toHaveLength(0);
	});

	it('keeps going when the server cannot be asked', async () => {
		store.lists = { ...store.lists, ...here(9) };
		getVersion.mockRejectedValue(new Error('down'));
		summariseItemChanges.mockRejectedValue(new Error('down'));

		await sinceSummary.begin(Promise.resolve());

		expect(sinceSummary.lines).toEqual([]);
	});
});
