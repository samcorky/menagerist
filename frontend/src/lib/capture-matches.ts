import type {
	LookupGroupResponse,
	LookupRecordResponse,
	TypeSourceResponse
} from '$lib/api/client';

// What adding an item offers from the sources: the records they have for a scanned code or a
// typed name.
// Pure, so each rule has a test.

export type CaptureMatch = {
	provider: string;
	providerLabel: string;
	kind: string;
	record: LookupRecordResponse;
	/** The person's item types that take this record; the first is the one suggested. */
	typeIds: string[];
};

/** The source and kind pairs to ask: every turned-on source the type is set up to use. */
export function kindsToAsk(
	sources: readonly TypeSourceResponse[]
): { provider: string; kind: string }[] {
	const asked = sources
		.filter((source) => source.enabled)
		.map((source) => ({ provider: source.provider, kind: source.kind }));
	return asked.filter(
		(a, at) => asked.findIndex((b) => b.provider === a.provider && b.kind === a.kind) === at
	);
}

/** How many records are listed: enough to find the one meant, short enough for a sheet. */
const MOST_LISTED = 5;

/**
 * The records the groups hold, in the order the sources gave them; a failed group has none.
 * `typeId` is the type already chosen. Without one, only records some type of the person's can
 * take are kept, so that choosing one can suggest the type too.
 */
export function matchesOf(groups: readonly LookupGroupResponse[], typeId?: string): CaptureMatch[] {
	const matches = groups.flatMap((group) => {
		const typeIds = typeId ? [typeId] : (group.type_ids ?? []);
		if (typeIds.length === 0) return [];
		return group.records.map((record) => ({
			provider: group.provider,
			providerLabel: group.provider_label,
			kind: group.kind,
			record,
			typeIds
		}));
	});
	return matches.slice(0, MOST_LISTED);
}

/** The shortest typed name worth asking the sources about. */
const SHORTEST_NAME = 3;

/** What to ask the sources: the scanned code, else the typed name once it says something. */
export function textToAsk(code: string | null, name: string): string | null {
	if (code) return code;
	const typed = name.trim();
	return typed.length >= SHORTEST_NAME ? typed : null;
}

/**
 * The match to fill in without asking: when the code names exactly one record. A code such as
 * an ISBN names one edition; several records mean the person chooses.
 */
export function confidentMatch(matches: readonly CaptureMatch[]): CaptureMatch | null {
	return matches.length === 1 ? matches[0] : null;
}

/** The line that tells records apart: their details, as the Sources page shows them. */
export const matchDetail = (match: CaptureMatch) => match.record.details.slice(0, 2).join(' · ');
