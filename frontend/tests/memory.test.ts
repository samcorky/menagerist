import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MemoryEntryResponse } from '../src/lib/api/client';

const { getMyMemory, syncMyMemoryList, offline } = vi.hoisted(() => ({
	getMyMemory: vi.fn(),
	syncMyMemoryList: vi.fn(),
	offline: { offline: false }
}));
vi.mock('$lib/api/client', () => ({ getMyMemory, syncMyMemoryList }));
vi.mock('$lib/offline.svelte', () => ({ offlineController: offline }));

import { MemoryController, withChanges, type Change } from '../src/lib/memory.svelte';

const KEY = 'menagerist:memory:';
const SEARCHES = 'palette.searches';

const entry = (key: string, over: Partial<MemoryEntryResponse> = {}): MemoryEntryResponse => ({
	key,
	value: { text: key },
	at: '2026-12-20T10:00:00Z',
	removed: false,
	...over
});
const change = (key: string, removed = false): Change => ({
	key,
	value: removed ? {} : { text: key },
	removed,
	at: '2026-12-20T11:00:00Z'
});

function memoryStorage(): Storage {
	const data = new Map<string, string>();
	return {
		get length() {
			return data.size;
		},
		key: (index: number) => [...data.keys()][index] ?? null,
		getItem: (key: string) => data.get(key) ?? null,
		setItem: (key: string, value: string) => void data.set(key, value),
		removeItem: (key: string) => void data.delete(key),
		clear: () => data.clear()
	};
}

const answered = (data: unknown) => ({ data, response: { status: 200 } });
const refused = (status: number) => ({ error: {}, response: { status } });

beforeEach(() => {
	vi.stubGlobal('localStorage', memoryStorage());
	vi.useFakeTimers();
	offline.offline = false;
	getMyMemory.mockResolvedValue(answered({ lists: {} }));
});

afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.resetAllMocks();
});

describe('withChanges', () => {
	it('puts each change on top, replacing the same key, newest first', () => {
		const shown = withChanges(SEARCHES, [entry('a'), entry('b')], [change('b'), change('c')]);
		expect(shown.map((e) => e.key)).toEqual(['c', 'b', 'a']);
	});

	it('keeps a forgotten mark in the list so it hides the entry beneath', () => {
		const shown = withChanges(SEARCHES, [entry('a')], [change('a', true)]);
		expect(shown).toHaveLength(1);
		expect(shown[0].removed).toBe(true);
	});

	it("keeps only as many as the list's limit", () => {
		const base = Array.from({ length: 6 }, (_, n) => entry(`q${n}`));
		expect(withChanges(SEARCHES, base, [change('new')]).map((e) => e.key)).toEqual([
			'new',
			'q0',
			'q1',
			'q2',
			'q3',
			'q4'
		]);
	});
});

describe('the memory controller', () => {
	it('shows what is remembered at once and sends it after a short wait', async () => {
		const memory = new MemoryController();
		await memory.load('u1');
		syncMyMemoryList.mockResolvedValue(answered([entry('dune')]));
		getMyMemory.mockResolvedValue(answered({ lists: { [SEARCHES]: [entry('dune')] } }));

		memory.remember(SEARCHES, 'dune', { text: 'Dune' });

		expect(memory.entries(SEARCHES).map((e) => e.key)).toEqual(['dune']);
		expect(syncMyMemoryList).not.toHaveBeenCalled();
		await vi.advanceTimersByTimeAsync(1600);
		expect(syncMyMemoryList).toHaveBeenCalledWith({
			path: { list_key: SEARCHES },
			body: { entries: [{ key: 'dune', value: { text: 'Dune' }, removed: false }] }
		});
		expect(memory.entries(SEARCHES).map((e) => e.key)).toEqual(['dune']);
	});

	it("takes the server's list as the truth once sent, other devices' entries included", async () => {
		const memory = new MemoryController();
		await memory.load('u1');
		const held = [entry('dune'), entry('alien')];
		syncMyMemoryList.mockResolvedValue(answered(held));
		getMyMemory.mockResolvedValue(answered({ lists: { [SEARCHES]: held } }));

		memory.remember(SEARCHES, 'dune', { text: 'Dune' });
		await vi.advanceTimersByTimeAsync(1600);

		expect(memory.entries(SEARCHES).map((e) => e.key)).toEqual(['dune', 'alien']);
	});

	it('reads what other devices added when it syncs, and drops lists the server no longer has', async () => {
		const memory = new MemoryController();
		getMyMemory.mockResolvedValue(answered({ lists: { [SEARCHES]: [entry('alien')] } }));
		await memory.load('u1');
		expect(memory.entries(SEARCHES).map((e) => e.key)).toEqual(['alien']);

		getMyMemory.mockResolvedValue(answered({ lists: {} }));
		await memory.sync();
		expect(memory.entries(SEARCHES)).toEqual([]);
	});

	it('hides what another device forgot', async () => {
		const memory = new MemoryController();
		getMyMemory.mockResolvedValue(
			answered({ lists: { [SEARCHES]: [entry('dune', { removed: true, value: {} })] } })
		);
		await memory.load('u1');
		expect(memory.entries(SEARCHES)).toEqual([]);
	});

	it('forgets a whole list as one forget for each entry', async () => {
		const memory = new MemoryController();
		getMyMemory.mockResolvedValue(answered({ lists: { [SEARCHES]: [entry('a'), entry('b')] } }));
		await memory.load('u1');
		syncMyMemoryList.mockResolvedValue(answered([]));

		memory.forgetAll(SEARCHES);

		expect(memory.entries(SEARCHES)).toEqual([]);
		await vi.advanceTimersByTimeAsync(1600);
		const sent = syncMyMemoryList.mock.calls[0][0].body.entries;
		expect(sent.map((e: { key: string; removed: boolean }) => [e.key, e.removed])).toEqual([
			['a', true],
			['b', true]
		]);
	});

	it('keeps what is unsent when the server cannot be reached, and sends it next time', async () => {
		const memory = new MemoryController();
		await memory.load('u1');
		syncMyMemoryList.mockRejectedValueOnce(new Error('down'));
		memory.remember(SEARCHES, 'dune', { text: 'Dune' });
		await vi.advanceTimersByTimeAsync(1600);
		expect(memory.entries(SEARCHES).map((e) => e.key)).toEqual(['dune']);

		syncMyMemoryList.mockResolvedValue(answered([entry('dune')]));
		await memory.sync();

		expect(syncMyMemoryList).toHaveBeenCalledTimes(2);
		expect(syncMyMemoryList.mock.calls[1][0].body.entries).toHaveLength(1);
	});

	it('drops a batch the server refuses, so it is not sent for ever', async () => {
		const memory = new MemoryController();
		await memory.load('u1');
		syncMyMemoryList.mockResolvedValue(refused(400));
		memory.remember(SEARCHES, 'dune', { text: 'Dune' });
		await vi.advanceTimersByTimeAsync(1600);
		await memory.sync();

		expect(syncMyMemoryList).toHaveBeenCalledTimes(1);
	});

	it('sends nothing while offline, and nothing without a signed-in person', async () => {
		const memory = new MemoryController();
		memory.remember(SEARCHES, 'early', { text: 'Early' });
		expect(memory.entries(SEARCHES)).toEqual([]);

		await memory.load('u1');
		getMyMemory.mockClear();
		offline.offline = true;
		await memory.sync();
		expect(getMyMemory).not.toHaveBeenCalled();
	});

	it('shows the kept copy at once on the next visit, and clears it at sign-out', async () => {
		const first = new MemoryController();
		await first.load('u1');
		first.remember(SEARCHES, 'dune', { text: 'Dune' });

		syncMyMemoryList.mockRejectedValue(new Error('down'));
		getMyMemory.mockRejectedValue(new Error('down'));
		const second = new MemoryController();
		await second.load('u1');
		expect(second.entries(SEARCHES).map((e) => e.key)).toEqual(['dune']);

		second.clear();
		expect(second.entries(SEARCHES)).toEqual([]);
		expect(localStorage.getItem(KEY + 'u1')).toBeNull();
	});

	it("never shows one person's lists to the next on the same device", async () => {
		const memory = new MemoryController();
		await memory.load('u1');
		memory.remember(SEARCHES, 'dune', { text: 'Dune' });
		memory.clear();

		await memory.load('u2');

		expect(memory.entries(SEARCHES)).toEqual([]);
	});
});
