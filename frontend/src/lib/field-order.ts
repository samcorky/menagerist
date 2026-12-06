import type { SourceRow } from '$lib/enrich-from';

// Which source a field takes its value from when several give one. A type's source order is the
// default; a field can name a source to go first for it. The editor offers one preferred source
// per field, which the server holds as that source's place (0) for the field.

/** The fields two sources or more send somewhere in the type, which is where a choice matters. */
export function sharedTargets(rows: readonly SourceRow[]): string[] {
	const counts = new Map<string, number>();
	for (const row of rows) {
		for (const target of new Set(Object.values(row.mapping))) {
			counts.set(target, (counts.get(target) ?? 0) + 1);
		}
	}
	return [...counts].filter(([, count]) => count > 1).map(([target]) => target);
}

/** The sources that send something to `target`. */
export function sourcesFor(rows: readonly SourceRow[], target: string): SourceRow[] {
	return rows.filter((row) => Object.values(row.mapping).includes(target));
}

/** The source preferred for `target`, or an empty string while the type's order decides. */
export function preferredFor(rows: readonly SourceRow[], target: string): string {
	return rows.find((row) => row.fieldRank[target] === 0)?.provider ?? '';
}

/** Prefer `provider` for `target`, or return it to the type's order with an empty string. */
export function preferSource(rows: SourceRow[], target: string, provider: string): SourceRow[] {
	return rows.map((row) => {
		const { [target]: _dropped, ...rest } = row.fieldRank;
		void _dropped;
		return { ...row, fieldRank: row.provider === provider ? { ...rest, [target]: 0 } : rest };
	});
}
