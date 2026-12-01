import type {
	EnrichmentProviderResponse,
	LookupGroupResponse,
	LookupRecordResponse
} from '$lib/api/client';

// What the lookup section shows and sends: the kinds a person can tick, which are ticked, the
// request, the order of the groups and the one action each result gets. Pure, so each rule is held
// by a test and the search popup and the search page share them.

/** A kind of record at a source, as one key: "tmdb:movie". */
export const kindKey = (provider: string, kind: string) => `${provider}:${kind}`;

export type KindChip = {
	key: string;
	provider: string;
	kind: string;
	/** "Films". */
	label: string;
	/** "TMDB", to tell two sources' kinds of the same name apart. */
	source: string;
	pressed: boolean;
};

/** Every kind of every turned-on source, ticked when it is among those asked. */
export function kindChips(
	providers: readonly EnrichmentProviderResponse[],
	asked: ReadonlySet<string>
): KindChip[] {
	return providers.flatMap((provider) =>
		provider.kinds.map((kind) => {
			const key = kindKey(provider.key, kind.key);
			return {
				key,
				provider: provider.key,
				kind: kind.key,
				label: kind.label,
				source: provider.label,
				pressed: asked.has(key)
			};
		})
	);
}

/** The kinds an answer covers, which is what was asked: the first answer says which the types use. */
export function askedKinds(groups: readonly LookupGroupResponse[]): Set<string> {
	return new Set(groups.map((group) => kindKey(group.provider, group.kind)));
}

/** The kinds after one is ticked or unticked. */
export function toggled(asked: ReadonlySet<string>, chip: Pick<KindChip, 'key'>): Set<string> {
	const next = new Set(asked);
	if (next.has(chip.key)) next.delete(chip.key);
	else next.add(chip.key);
	return next;
}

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
