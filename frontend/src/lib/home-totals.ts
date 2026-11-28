import { everythingQuery } from '$lib/dashboard';
import { preferences, type PreferenceOutcome } from '$lib/preferences.svelte';
import type { Query } from '$lib/query/types';
import type { Total } from '$lib/totals';

// The totals Home shows: a hidden per-person setting, kept as a list of strings because a
// setting is a flat value. `automatic` alone (the default) lets the client pick; an empty list
// shows none. Each string is `function:type/key`, `function:origin=<saved field id>` or `count`.
const KEY = 'home.totals';
export const AUTOMATIC = 'automatic';

/** The items Home's totals are taken over: every item. */
export const homeTotalsQuery = (): Query => everythingQuery();

const FUNCTIONS = new Set(['count', 'sum', 'avg', 'min', 'max', 'distinct']);

/** One total as the setting keeps it. */
export function totalToToken(total: Total): string {
	if (total.origin) return `${total.fn}:origin=${total.origin}`;
	if (total.type && total.key) return `${total.fn}:${total.type}/${total.key}`;
	return total.fn;
}

/** A total from its setting string; null for one the server would not have kept. */
export function tokenToTotal(token: string): Total | null {
	if (token === 'count') return { fn: 'count' };
	const colon = token.indexOf(':');
	if (colon < 0) return null;
	const fn = token.slice(0, colon);
	const field = token.slice(colon + 1);
	if (!FUNCTIONS.has(fn) || fn === 'count') return null;
	const measure = fn as Total['fn'];
	if (field.startsWith('origin=')) {
		const origin = field.slice('origin='.length);
		return origin ? { fn: measure, origin } : null;
	}
	const slash = field.indexOf('/');
	if (slash <= 0 || slash === field.length - 1) return null;
	return { fn: measure, type: field.slice(0, slash), key: field.slice(slash + 1) };
}

/** The setting's value as totals: null for the automatic ones, else the person's own list. */
export function chosenFromSetting(value: unknown): Total[] | null {
	if (!Array.isArray(value)) return null;
	if (value.length === 1 && value[0] === AUTOMATIC) return null;
	return value.flatMap((token) => (typeof token === 'string' ? (tokenToTotal(token) ?? []) : []));
}

/** What to save: null (automatic) as the marker, a list as its strings. */
export function settingFromChosen(chosen: Total[] | null): string[] {
	return chosen === null ? [AUTOMATIC] : chosen.map(totalToToken);
}

/** The totals the person chose for Home, or null when they are automatic. */
export function homeTotalsChosen(): Total[] | null {
	return chosenFromSetting(preferences.value(KEY));
}

export function saveHomeTotals(chosen: Total[] | null): Promise<PreferenceOutcome> {
	return preferences.save(KEY, settingFromChosen(chosen));
}
