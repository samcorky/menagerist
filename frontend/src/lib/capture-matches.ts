import type {
	LookupGroupResponse,
	LookupRecordResponse,
	TypeSourceResponse
} from '$lib/api/client';

// What Quick capture offers after a scan: the records the type's sources have for the code.
// Pure, so each rule has a test.

export type CaptureMatch = {
	provider: string;
	providerLabel: string;
	kind: string;
	record: LookupRecordResponse;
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

/** Every record the groups hold, in the order the sources gave them; a failed group has none. */
export function matchesOf(groups: readonly LookupGroupResponse[]): CaptureMatch[] {
	return groups.flatMap((group) =>
		group.records.map((record) => ({
			provider: group.provider,
			providerLabel: group.provider_label,
			kind: group.kind,
			record
		}))
	);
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
