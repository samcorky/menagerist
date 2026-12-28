import type {
	ApplyComparisonRequest,
	CombinedReviewResponse,
	CombinedRowResponse,
	SourceStateResponse
} from '$lib/api/client';
import { formatDateTime, formatRelativeTime } from '$lib/format-date';
import { newField, type NewFieldKind } from '$lib/new-field';
import { sourceFieldName, valueText } from '$lib/review';

/** One linked source in From your sources: when it was read, or why nothing shows from it. */
export type SourceCard = {
	provider: string;
	label: string;
	/** "Read 3 days ago", or null when nothing has been read from it. */
	when: string | null;
	/** The exact date and time it was read, for a tooltip. */
	exact: string | null;
	readAt: string | null;
	/** Why it shows nothing, or null for a source that was read. */
	note: string | null;
	attribution: string | null;
	/** Whether it can be refreshed: a source the item is linked to and that is on. */
	refreshable: boolean;
};

export function sourceCard(state: SourceStateResponse, now: Date = new Date()): SourceCard {
	const readAt = state.read_at ?? null;
	return {
		provider: state.provider,
		label: state.label,
		when: readAt ? `Read ${formatRelativeTime(readAt, now)}` : null,
		exact: readAt ? formatDateTime(readAt).local : null,
		readAt,
		note: cardNote(state),
		attribution: state.attribution,
		refreshable: state.status === 'read' || state.status === 'not_yet_read'
	};
}

function cardNote(state: SourceStateResponse): string | null {
	switch (state.status) {
		case 'read':
			return null;
		case 'not_yet_read':
			return 'Nothing kept from it yet. Refresh to read it.';
		case 'not_matched':
			return 'Not linked to a record.';
		case 'off':
			return 'Turned off.';
		case 'not_kept':
			return "Its terms don't let its values be kept, so nothing shows here.";
		default:
			return state.message ?? "Couldn't be read.";
	}
}

/** A source's value for a field, as the panel shows it. */
export type PanelValue = { provider: string; label: string; text: string };

/** One fact the sources give, and what adding it takes. */
export type PanelRow = {
	target: string;
	label: string;
	/** One value when the sources agree, else each source's. */
	values: PanelValue[];
	/** Which sources agree on it, or null when they differ. */
	agreeing: string[] | null;
	/** `add` takes the one value, `choose` asks which, `have` is already on the item. */
	action: 'add' | 'choose' | 'have';
	/** Whether adding replaces a value the item has. */
	replaces: boolean;
};

const joined = (names: string[]) =>
	names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;

/** The facts the sources give for the item's fields, those still to decide first. */
export function panelRows(review: CombinedReviewResponse): PanelRow[] {
	const labels = sourceLabels(review);
	const rows = review.rows.map((row) => panelRow(row, review.fields, labels));
	return [
		...rows.filter((row) => row.action !== 'have'),
		...rows.filter((row) => row.action === 'have')
	];
}

function panelRow(
	row: CombinedRowResponse,
	fields: Record<string, string>,
	labels: Record<string, string>
): PanelRow {
	const values = row.offers.map((offer) => ({
		provider: offer.provider,
		label: labels[offer.provider] ?? offer.provider,
		text: valueText(offer.value)
	}));
	const differ = row.outcome === 'differ';
	return {
		target: row.target,
		label: fields[row.target] ?? row.target,
		values: differ ? values : values.slice(0, 1),
		agreeing: differ ? null : values.map((value) => value.label),
		action: row.status === 'same' ? 'have' : differ ? 'choose' : 'add',
		replaces: row.status !== 'same' && row.current !== null && row.current !== undefined
	};
}

/** Where a value came from, in words: "TMDB and Wikidata agree", or the one source. */
export function agreementWords(row: PanelRow): string {
	if (row.action === 'have') return 'Already on this item';
	if (row.agreeing === null) return 'Sources differ';
	return row.agreeing.length > 1 ? `${joined(row.agreeing)} agree` : row.agreeing[0];
}

/** A source field that goes to no field yet, offered as a new field. */
export type NewFact = {
	provider: string;
	sourceField: string;
	label: string;
	source: string;
	text: string;
	kind: NewFieldKind;
};

export function newFacts(review: CombinedReviewResponse): NewFact[] {
	const labels = sourceLabels(review);
	return review.unmapped
		.filter((found) => found.new_kinds.length > 0)
		.map((found) => ({
			provider: found.provider,
			sourceField: found.source_field,
			label: sourceFieldName(found.source_field),
			source: labels[found.provider] ?? found.provider,
			text: valueText(found.value),
			kind: found.new_kinds[0] as NewFieldKind
		}));
}

/** The apply that adds one source's value to one field, from what was kept. */
export function addBody(
	review: CombinedReviewResponse,
	target: string,
	provider: string
): ApplyComparisonRequest {
	return { version: review.version, fields: [{ target, provider }], kept: true };
}

/** The apply that adds a field for a source's value and fills it, from what was kept. */
export function addFieldBody(
	review: CombinedReviewResponse,
	fact: Pick<NewFact, 'provider' | 'sourceField' | 'label' | 'kind'>
): ApplyComparisonRequest {
	const added = newField(fact.label, fact.kind, review.taken_keys);
	return {
		version: review.version,
		fields: [{ target: added.key, provider: fact.provider }],
		kept: true,
		mappings: { [fact.provider]: { [fact.sourceField]: added.key } },
		new_fields: [added]
	};
}

function sourceLabels(review: CombinedReviewResponse): Record<string, string> {
	return Object.fromEntries(review.sources.map((source) => [source.provider, source.label]));
}

/** Whether anything shows in the panel: a source to read, or a fact to add. */
export function hasSources(review: CombinedReviewResponse): boolean {
	return review.sources.some((source) => source.status !== 'off');
}
