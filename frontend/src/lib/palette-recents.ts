// What a person searched for and opened from the search popup, kept on this device under their
// own account so another person signing in here does not see it. Storage can be missing or
// blocked, so every access falls back instead of throwing.
const PREFIX = 'menagerist:palette-recents:';

/** Rows kept of each kind, so the list stays a glance and not a history. */
export const RECENT_LIMIT = 6;

export type RecentOpened = {
	kind: 'item' | 'collection';
	ref: string;
	title: string;
	/** A collection's address segment; items have none. */
	slug?: string;
	/** An item's type slug, for its icon. */
	type?: string;
};

export type Recents = { searches: string[]; opened: RecentOpened[] };

const empty = (): Recents => ({ searches: [], opened: [] });

function isOpened(value: unknown): value is RecentOpened {
	if (!value || typeof value !== 'object') return false;
	const row = value as Record<string, unknown>;
	return (
		(row.kind === 'item' || row.kind === 'collection') &&
		typeof row.ref === 'string' &&
		typeof row.title === 'string'
	);
}

export function readRecents(userId: string | undefined): Recents {
	if (!userId) return empty();
	try {
		const raw = localStorage.getItem(PREFIX + userId);
		const parsed = raw ? (JSON.parse(raw) as Partial<Recents>) : {};
		return {
			searches: Array.isArray(parsed.searches)
				? parsed.searches.filter((s): s is string => typeof s === 'string')
				: [],
			opened: Array.isArray(parsed.opened) ? parsed.opened.filter(isOpened) : []
		};
	} catch {
		return empty();
	}
}

function write(userId: string, recents: Recents): void {
	try {
		localStorage.setItem(PREFIX + userId, JSON.stringify(recents));
	} catch {
		// Not remembering is harmless.
	}
}

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

/** Remember a search; the newest comes first and a repeat moves up rather than doubling. */
export function rememberSearch(userId: string | undefined, text: string): Recents {
	const query = text.trim();
	const before = readRecents(userId);
	if (!userId || query === '') return before;
	const next = {
		...before,
		searches: [query, ...before.searches.filter((s) => !same(s, query))].slice(0, RECENT_LIMIT)
	};
	write(userId, next);
	return next;
}

/** Remember an opened result, newest first, once each. */
export function rememberOpened(userId: string | undefined, row: RecentOpened): Recents {
	const before = readRecents(userId);
	if (!userId) return before;
	const next = {
		...before,
		opened: [
			row,
			...before.opened.filter((o) => !(o.kind === row.kind && o.ref === row.ref))
		].slice(0, RECENT_LIMIT)
	};
	write(userId, next);
	return next;
}

export function clearRecents(userId: string | undefined): Recents {
	if (userId) {
		try {
			localStorage.removeItem(PREFIX + userId);
		} catch {
			// Nothing to forget.
		}
	}
	return empty();
}
