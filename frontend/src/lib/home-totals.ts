import { everythingQuery } from '$lib/dashboard';
import { preferences, type PreferenceOutcome } from '$lib/preferences.svelte';
import type { Query } from '$lib/query/types';
import { isPlacePart, isSplit, type PlaceField, type Total } from '$lib/totals';

// The totals Home shows: a hidden per-person setting holding an object, `{ automatic, measures }`.
// While `automatic` is true (the default) the client picks; otherwise `measures` is the person's
// own list, empty for none. The server returns every measure key, null when unused.
const KEY = 'home.totals';

/** The items Home's totals are taken over: every item. */
export const homeTotalsQuery = (): Query => everythingQuery();

const FUNCTIONS = new Set(['count', 'missing', 'sum', 'avg', 'min', 'max', 'distinct']);

function text(value: unknown): string | undefined {
	return typeof value === 'string' && value !== '' ? value : undefined;
}

/** A measure from the setting, without its null keys; null for one that is not a total. */
function measureOf(value: unknown): Total | null {
	if (typeof value !== 'object' || value === null) return null;
	const raw = value as Record<string, unknown>;
	if (typeof raw.fn !== 'string' || !FUNCTIONS.has(raw.fn)) return null;
	const total: Total = { fn: raw.fn as Total['fn'] };
	for (const name of ['type', 'key', 'origin'] as const) {
		const part = text(raw[name]);
		if (part !== undefined) total[name] = part;
	}
	if (raw.on === 'connections') total.on = 'connections';
	if (isSplit(raw.by)) total.by = raw.by;
	if (isPlacePart(raw.by) && typeof raw.of === 'object' && raw.of !== null) {
		const of: PlaceField = {};
		for (const name of ['type', 'key', 'origin'] as const) {
			const part = text((raw.of as Record<string, unknown>)[name]);
			if (part !== undefined) of[name] = part;
		}
		total.of = of;
	}
	return total;
}

/** A list of totals from a setting, without the entries that are not totals. */
export function measuresFromSetting(value: unknown): Total[] {
	return Array.isArray(value) ? value.flatMap((measure) => measureOf(measure) ?? []) : [];
}

/** The setting's value as totals: null for the automatic ones, else the person's own list. */
export function chosenFromSetting(value: unknown): Total[] | null {
	if (typeof value !== 'object' || value === null || Array.isArray(value)) return null;
	const { automatic, measures } = value as { automatic?: unknown; measures?: unknown };
	if (automatic !== false || !Array.isArray(measures)) return null;
	return measuresFromSetting(measures);
}

/** What to save: automatic, or the person's own list (empty for none). */
export function settingFromChosen(chosen: Total[] | null): {
	automatic: boolean;
	measures: Total[];
} {
	return chosen === null
		? { automatic: true, measures: [] }
		: { automatic: false, measures: chosen };
}

/** The totals the person chose for Home, or null when they are automatic. */
export function homeTotalsChosen(): Total[] | null {
	return chosenFromSetting(preferences.value(KEY));
}

export function saveHomeTotals(chosen: Total[] | null): Promise<PreferenceOutcome> {
	return preferences.save(KEY, settingFromChosen(chosen));
}
