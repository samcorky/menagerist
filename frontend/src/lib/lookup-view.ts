import type { LookupGroupResponse, LookupRecordResponse } from '$lib/api/client';

// How the Sources page asks for records and words what comes back: the request, the order of the
// groups and the one action each record gets. Pure, so each rule is held by a test.

/** A kind of record at a source, as one key: "tmdb:movie". */
export const kindKey = (provider: string, kind: string) => `${provider}:${kind}`;

/**
 * The request body: the text, and the kinds when the person has chosen them. The first lookup
 * names none, so the server asks the kinds the person's types use.
 */
export function requestBody(
	text: string,
	chosen: ReadonlySet<string> | null
): { text: string; kinds?: { provider: string; kind: string }[] } {
	if (chosen === null) return { text };
	return {
		text,
		kinds: [...chosen].map((key) => {
			const at = key.indexOf(':');
			return { provider: key.slice(0, at), kind: key.slice(at + 1) };
		})
	};
}

/** Groups with a record first, then the empty ones, each in the order the server gave them. */
export function orderedGroups(groups: readonly LookupGroupResponse[]): LookupGroupResponse[] {
	const found = groups.filter((group) => group.records.length > 0);
	return [...found, ...groups.filter((group) => group.records.length === 0)];
}

/** "Films · TMDB". */
export const groupHeading = (group: LookupGroupResponse) =>
	`${group.kind_label} · ${group.provider_label}`;

export type RecordAction =
	/** An item is already matched to the record: go to it. */
	| { kind: 'open'; itemId: string }
	/** One or more of the person's types can take the record. */
	| { kind: 'add'; typeIds: string[] }
	/** No type can take it; it can still be opened at its source. */
	| { kind: 'none' };

/** Names one source's record, to tell which is being added while one is. */
export function recordKey(provider: string, externalId: string): string {
	return `${provider}:${externalId}`;
}

/** The action a result gets: open what is already there, else add it, else nothing. */
export function recordAction(
	group: Pick<LookupGroupResponse, 'type_ids'>,
	record: Pick<LookupRecordResponse, 'item_ids'>
): RecordAction {
	if (record.item_ids.length > 0) return { kind: 'open', itemId: record.item_ids[0] };
	if (group.type_ids.length > 0) return { kind: 'add', typeIds: group.type_ids };
	return { kind: 'none' };
}

/** The sentence under a group that is empty or could not be asked. */
export function groupNote(group: LookupGroupResponse): string | null {
	if (group.failure) return group.failure;
	if (group.records.length === 0) return 'Nothing found.';
	return null;
}

/** Whether a group with records has no type to take them, so they can only be looked at. */
export const lookOnly = (group: Pick<LookupGroupResponse, 'type_ids' | 'records'>) =>
	group.records.length > 0 && group.type_ids.length === 0;
