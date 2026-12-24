export type UnitEntry = { key: string; factor?: number };

/** The most units a field may keep; the server refuses more. */
export const MAX_UNITS = 50;

/**
 * Keep a list's factors meaning "worth in the first unit". When the first unit changes (the old
 * one was removed) each factor is divided by the new first's, or all are dropped when it has none.
 */
export function rebased(list: UnitEntry[]): UnitEntry[] {
	const base = list[0]?.factor;
	if (base === 1) return list;
	return list.map((u, i) => {
		if (i === 0) return { key: u.key, ...(base === undefined ? {} : { factor: 1 }) };
		return base !== undefined && u.factor !== undefined
			? { key: u.key, factor: Number((u.factor / base).toPrecision(12)) }
			: { key: u.key };
	});
}

/** A shipped list's units added to a field's own; ones it already has are left as they are. */
export function withUnitsFrom(own: UnitEntry[], shipped: UnitEntry[]): UnitEntry[] {
	if (own.length === 0) return shipped.slice(0, MAX_UNITS).map((u) => ({ ...u }));
	const have = new Set(own.map((u) => u.key.toLowerCase()));
	// Factors only mean the same when both lists count from the same first unit.
	const sameBase =
		own[0].factor === 1 &&
		shipped[0]?.factor === 1 &&
		own[0].key.toLowerCase() === shipped[0].key.toLowerCase();
	const added = shipped
		.filter((u) => !have.has(u.key.toLowerCase()))
		.map((u) => (sameBase && u.factor ? { ...u } : { key: u.key }));
	return [...own, ...added].slice(0, MAX_UNITS);
}
