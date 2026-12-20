import { getMyMemory, syncMyMemoryList, type MemoryEntryResponse } from '$lib/api/client';
import { offlineController } from '$lib/offline.svelte';

// What the app remembers for the signed-in person (recent searches, suggestions turned down):
// kept on this device first, and synced with the server in the background so it follows them
// to every other device. A copy is kept per account, and removed when the session ends, so a
// shared browser never shows one person's lists to another.
const PREFIX = 'menagerist:memory:';

/** How long to wait after a change before sending it, so a burst goes in one request. */
const SEND_AFTER_MS = 1500;

/**
 * How many entries each list keeps. The server drops the oldest past these, so the copy does
 * the same and shows what the server will keep.
 */
export const LIMITS: Record<string, number> = {
	'palette.searches': 6,
	'palette.opened': 6,
	'name_matches.dismissed': 500,
	'sources.waiting_seen': 1,
	'home.last_here': 1,
	'home.summary_dismissed': 1,
	'home.version_seen': 1
};
const DEFAULT_LIMIT = 50;

export type MemoryValue = Record<string, string>;
export type MemoryEntry = MemoryEntryResponse;

/** Something that happened on this device and has not reached the server yet. */
export type Change = { key: string; value: MemoryValue; removed: boolean; at: string };

type Copy = { base: Record<string, MemoryEntry[]>; pending: Record<string, Change[]> };

/**
 * The list as this device shows it: what the server last said, with this device's own
 * unsent changes on top, newest first.
 */
export function withChanges(
	list: string,
	base: readonly MemoryEntry[],
	changes: readonly Change[]
): MemoryEntry[] {
	let entries = [...base];
	for (const change of changes) {
		entries = [
			{ key: change.key, value: change.value, at: change.at, removed: change.removed },
			...entries.filter((entry) => entry.key !== change.key)
		];
	}
	return entries.slice(0, LIMITS[list] ?? DEFAULT_LIMIT);
}

function readCopy(owner: string): Copy {
	try {
		const parsed = JSON.parse(localStorage.getItem(PREFIX + owner) ?? 'null') as Partial<Copy>;
		return { base: parsed?.base ?? {}, pending: parsed?.pending ?? {} };
	} catch {
		return { base: {}, pending: {} };
	}
}

function writeCopy(owner: string, copy: Copy): void {
	try {
		localStorage.setItem(PREFIX + owner, JSON.stringify(copy));
	} catch {
		// Storage is full or blocked: the server still has it.
	}
}

function removeCopies(): void {
	try {
		const keys: string[] = [];
		for (let i = 0; i < localStorage.length; i++) {
			const name = localStorage.key(i);
			if (name?.startsWith(PREFIX)) keys.push(name);
		}
		for (const name of keys) localStorage.removeItem(name);
	} catch {
		// Nothing to clear when storage is unavailable.
	}
}

export class MemoryController {
	private base = $state.raw<Record<string, MemoryEntry[]>>({});
	private pending = $state.raw<Record<string, Change[]>>({});
	private owner: string | null = null;
	private timer: ReturnType<typeof setTimeout> | undefined;
	private syncing: Promise<void> | null = null;
	private attached = false;

	/** The list's entries, newest first, without the ones forgotten. */
	entries(list: string): MemoryEntry[] {
		return withChanges(list, this.base[list] ?? [], this.pending[list] ?? []).filter(
			(entry) => !entry.removed
		);
	}

	/** Remember something, or bring it to the top again; it shows at once and syncs later. */
	remember(list: string, key: string, value: MemoryValue = {}): void {
		this.queue(list, { key, value, removed: false });
	}

	/** Forget one entry here and on every device. */
	forget(list: string, key: string): void {
		this.queue(list, { key, value: {}, removed: true });
	}

	/** Forget every entry of a list. */
	forgetAll(list: string): void {
		for (const entry of this.entries(list)) this.forget(list, entry.key);
	}

	private queue(list: string, change: Omit<Change, 'at'>): void {
		if (!this.owner) return;
		// A timestamp for ordering the unsent changes, not state to react to.
		// eslint-disable-next-line svelte/prefer-svelte-reactivity
		const next = { ...change, at: new Date().toISOString() };
		this.pending = { ...this.pending, [list]: [...(this.pending[list] ?? []), next] };
		this.keep();
		clearTimeout(this.timer);
		this.timer = setTimeout(() => void this.sync(), SEND_AFTER_MS);
	}

	private keep(): void {
		if (this.owner) writeCopy(this.owner, { base: this.base, pending: this.pending });
	}

	/** Show the kept copy at once, then sync; a failed sync keeps the copy and what is unsent. */
	async load(owner: string): Promise<void> {
		if (this.owner !== owner) {
			this.owner = owner;
			const copy = readCopy(owner);
			this.base = copy.base;
			this.pending = copy.pending;
		}
		this.attach();
		await this.sync();
	}

	/** Forget the account's lists and every kept copy; called as the session ends. */
	clear(): void {
		clearTimeout(this.timer);
		this.owner = null;
		this.base = {};
		this.pending = {};
		removeCopies();
	}

	/** Send what is unsent, then read what the server holds. One at a time. */
	sync(): Promise<void> {
		if (!this.owner || offlineController.offline) return Promise.resolve();
		this.syncing ??= this.run(this.owner).finally(() => (this.syncing = null));
		return this.syncing;
	}

	private async run(owner: string): Promise<void> {
		try {
			for (const [list, changes] of Object.entries(this.pending)) {
				if (changes.length > 0 && !(await this.send(owner, list, changes))) return;
			}
			const result = await getMyMemory();
			if (this.owner !== owner || !result.data) return;
			const fresh = result.data.lists;
			// A list the server no longer holds is empty; one with unsent changes keeps them on top.
			const lists = [...Object.keys(this.base), ...Object.keys(fresh)];
			this.base = Object.fromEntries(
				lists
					.filter((list, i) => lists.indexOf(list) === i)
					.map((list) => [list, fresh[list] ?? []])
			);
			this.keep();
		} catch {
			// Unreachable: what is shown stays, and what is unsent goes next time.
		}
	}

	/** Send one list's changes; false when the server could not be reached. */
	private async send(owner: string, list: string, changes: Change[]): Promise<boolean> {
		const result = await syncMyMemoryList({
			path: { list_key: list },
			body: { entries: changes.map(({ key, value, removed }) => ({ key, value, removed })) }
		});
		if (this.owner !== owner) return false;
		const status = result.response?.status ?? 0;
		// A refused batch would be refused every time, so it is dropped rather than retried.
		const refused = status >= 400 && status < 500 && status !== 408 && status !== 429;
		if (!result.data && !refused) return false;
		if (result.data) this.base = { ...this.base, [list]: result.data };
		this.pending = { ...this.pending, [list]: (this.pending[list] ?? []).slice(changes.length) };
		this.keep();
		return true;
	}

	/** Sync again when the tab comes back or the network does, once. */
	private attach(): void {
		if (this.attached || typeof document === 'undefined') return;
		this.attached = true;
		document.addEventListener('visibilitychange', () => {
			if (document.visibilityState === 'visible') void this.sync();
		});
		window.addEventListener('online', () => void this.sync());
	}
}

export const memory = new MemoryController();
