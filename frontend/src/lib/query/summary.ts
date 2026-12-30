import { OPERATOR_LABELS, operatorTakesValue } from './operators';
import {
	fromMetres,
	isAreaValue,
	isBoxValue,
	isNearValue,
	UNIT_LABELS,
	type DistanceUnits
} from './place';
import {
	isGroup,
	MAX_CONNECTION_DEPTH,
	type Condition,
	type Group,
	type Operand,
	type Value
} from './types';

/** What a chip calls a field by key and kind on any item, and one copied from a saved field. */
export const ANY_TYPE_CHIP_LABEL = 'Any item type';
export const SAVED_FIELD_CHIP_LABEL = 'Saved field';

export type RelationshipInfo = {
	label: string;
	reverse_label: string | null;
	directional: boolean;
};

export type SummaryLookup = {
	/** The labels of one connection type's fields; null until it is known. */
	forConnection?(slug: string): SummaryLookup | null;
	/** What distances are written in; kilometres when absent. */
	distanceUnits?(): DistanceUnits;
	/** A saved area's name: null when it is gone, undefined until known. */
	areaName?(id: string): string | null | undefined;
	typeLabel(slug: string): string;
	/** What a source is called, such as "MusicBrainz"; when absent its key is used. */
	sourceLabel?(key: string): string | null;
	/** The label of a media set by its key; when absent the key is shown as words. */
	mediaSetLabel?(key: string): string | null;
	fieldLabel(type: string, key: string): string;
	/** The label of a field on any item type; when absent the key is used. */
	itemFieldLabel?(kind: string, key: string): string | null;
	/** Formats a plain value of a field on any item type; null leaves the default text. */
	formatItemValue?(kind: string, key: string, value: unknown): string | null;
	/** A saved field's label ("Acquisition › Date" for a column); null when it is gone. */
	savedFieldLabel?(origin: string, subKey: string | undefined): string | null;
	/** A saved field's kind, so its date conditions read like the others. */
	savedFieldKind?(origin: string, subKey: string | undefined): string | null;
	/** Formats a plain value of a saved field; null leaves the default text. */
	formatSavedValue?(origin: string, subKey: string | undefined, value: unknown): string | null;
	/** A table column's label ("Cast › Role"); when absent the raw column key is used. */
	subFieldLabel?(type: string, key: string, subKey: string): string | null;
	/**
	 * A collection's name: the name, null when it no longer exists, undefined while the
	 * collections are still loading (or when no lookup is given).
	 */
	collectionName?(id: string): string | null | undefined;
	/**
	 * A relationship type by slug: null when it no longer exists, undefined while the
	 * relationships are still loading (or when no lookup is given).
	 */
	relationship?(slug: string): RelationshipInfo | null | undefined;
	/** A linked item's name, with the same null / undefined meanings as `collectionName`. */
	itemName?(id: string): string | null | undefined;
	/** The field's kind, so date fields read like the Added / Changed conditions. */
	fieldKind?(type: string, key: string, subKey: string | undefined): string | null;
	/** Formats a plain field value (not a `rel` or `ref`); null leaves the default text. */
	formatValue?(
		type: string,
		key: string,
		subKey: string | undefined,
		value: unknown
	): string | null;
};

const UNITS: Record<string, string> = { d: 'day', w: 'week', m: 'month', y: 'year' };

/** Words for the date operators against an absolute date or a future offset. */
const DATE_OPERATOR_WORDS: Record<string, string> = {
	'=': 'on',
	'>': 'after',
	'>=': 'on or after',
	'<': 'before',
	'<=': 'on or before'
};
const FUTURE_OPERATOR_WORDS: Record<string, string> = {
	'=': '',
	'>': 'after',
	'>=': 'on or after',
	'<': 'before',
	'<=': 'on or before'
};

const plural = (count: number, unit: string) => `${count} ${unit}${count === 1 ? '' : 's'}`;

function parseRel(rel: unknown): { count: number; unit: string; past: boolean } | null {
	const match = typeof rel === 'string' ? /^([+-]?)(\d+)([dwmy])$/.exec(rel) : null;
	if (!match) return null;
	return { count: Number(match[2]), unit: UNITS[match[3]], past: match[1] === '-' };
}

function isRec(value: unknown): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function safeJson(value: unknown): string {
	try {
		return JSON.stringify(value) ?? String(value);
	} catch {
		return String(value);
	}
}

/** One value as text: field references, money, booleans and plain scalars. */
function operandText(operand: Operand | unknown, units: DistanceUnits = 'kilometres'): string {
	if (typeof operand === 'boolean') return operand ? 'yes' : 'no';
	if (isRec(operand)) {
		if (isNearValue(operand)) {
			const far = `${fromMetres(operand.radius_m, units)} ${UNIT_LABELS[units]}`;
			return `${far} of ${operand.lat}, ${operand.lon}`;
		}
		if (isBoxValue(operand)) {
			const { south, north, west, east } = operand;
			return `latitude ${south} to ${north}, longitude ${west} to ${east}`;
		}
		if (typeof operand.ref === 'string') return operand.ref;
		if (typeof operand.rel === 'string') return operand.rel;
		if (typeof operand.value === 'number' && typeof operand.currency === 'string')
			return `${operand.value.toFixed(2)} ${operand.currency}`;
		return safeJson(operand);
	}
	if (Array.isArray(operand)) return operand.map((each) => operandText(each)).join(', ');
	return String(operand);
}

type Format = (operand: unknown) => string;

function valueText(op: string, value: Value | undefined, format: Format = operandText): string {
	if (value === undefined) return '';
	if (op === 'between' && Array.isArray(value) && value.length === 2)
		return `${format(value[0])} and ${format(value[1])}`;
	return Array.isArray(value) ? value.map((each) => format(each)).join(', ') : format(value);
}

/** Uses the lookup's formatter for plain operands; references and offsets stay as they are. */
function fieldFormat(c: Extract<Condition, { kind: 'field' }>, lookup: SummaryLookup): Format {
	return (operand) => {
		if (isAreaValue(operand)) {
			const name = lookup.areaName?.(operand.area);
			return name === null ? 'a deleted area' : (name ?? '…');
		}
		// A place to search around is not a value of the field, so no field formatter reads it.
		if (isNearValue(operand) || isBoxValue(operand))
			return operandText(operand, lookup.distanceUnits?.());
		if (isRec(operand) && typeof operand.ref === 'string')
			return lookup.fieldLabel(c.type ?? '', operand.ref);
		const plain = !(isRec(operand) && ('ref' in operand || 'rel' in operand));
		if (plain) {
			try {
				const text =
					c.origin !== undefined
						? lookup.formatSavedValue?.(c.origin, c.sub_key, operand)
						: c.field_kind !== undefined
							? lookup.formatItemValue?.(c.field_kind, c.key ?? '', operand)
							: lookup.formatValue?.(c.type ?? '', c.key ?? '', c.sub_key, operand);
				if (typeof text === 'string') return text;
			} catch {
				// fall back to the default text
			}
		}
		return operandText(operand);
	};
}

function safe<T>(read: () => T): T | null {
	try {
		return read();
	} catch {
		return null;
	}
}

const DATE_KINDS = new Set(['date', 'partialdate']);

/** "Film: Rating", "Any item type › Status:" or "Saved field › Acquisition › Date:". */
function fieldHead(
	c: Extract<Condition, { kind: 'field' }>,
	lookup: SummaryLookup
): { head: string; kind: string | null | undefined } {
	const subKey = c.sub_key;
	const origin = c.origin;
	if (origin !== undefined) {
		const field = safe(() => lookup.savedFieldLabel?.(origin, subKey)) || SAVED_FIELD_CHIP_LABEL;
		const kind = safe(() => lookup.savedFieldKind?.(origin, subKey));
		return { head: `${SAVED_FIELD_CHIP_LABEL} › ${field}:`, kind };
	}
	const itemKind = c.field_kind;
	if (itemKind !== undefined) {
		const field = safe(() => lookup.itemFieldLabel?.(itemKind, c.key ?? '')) || (c.key ?? '');
		return { head: `${ANY_TYPE_CHIP_LABEL} › ${field}:`, kind: itemKind };
	}
	const label = lookup.fieldLabel(c.type ?? '', c.key ?? '');
	const sub = subKey ? safe(() => lookup.subFieldLabel?.(c.type ?? '', c.key ?? '', subKey)) : null;
	const field = subKey ? (sub ?? `${label} › ${subKey}`) : label;
	const kind = safe(() => lookup.fieldKind?.(c.type ?? '', c.key ?? '', c.sub_key));
	// A connection's own fields are read straight after its type, so they go unprefixed.
	const owner = lookup.typeLabel(c.type ?? '');
	return { head: owner ? `${owner}: ${field}` : field, kind };
}

/** How a place condition reads in a chip: "Where is within 5 km of …". */
function placeWords(kind: string | null | undefined, op: string): string | undefined {
	if (kind !== 'location') return undefined;
	if (op === 'empty') return 'is not set';
	return op === 'not_empty' ? 'is set' : undefined;
}

function describeField(c: Extract<Condition, { kind: 'field' }>, lookup: SummaryLookup): string {
	const { head, kind } = fieldHead(c, lookup);
	if (kind && DATE_KINDS.has(kind) && operatorTakesValue(c.op) && c.value !== undefined)
		return `${head} ${datePhrase(c.op, c.value, fieldFormat(c, lookup))}`;
	const op = placeWords(kind, c.op) ?? OPERATOR_LABELS[c.op] ?? c.op;
	const value = operatorTakesValue(c.op) ? valueText(c.op, c.value, fieldFormat(c, lookup)) : '';
	return `${head} ${op}${value ? ` ${value}` : ''}`;
}

function relOf(operand: unknown): ReturnType<typeof parseRel> {
	return isRec(operand) ? parseRel(operand.rel) : null;
}

/** A date operand on its own, for the ends of a range. */
function dateEnd(operand: unknown, format: Format = operandText): string {
	const rel = relOf(operand);
	if (!rel) return format(operand);
	if (rel.count === 0) return 'today';
	return rel.past
		? `${plural(rel.count, rel.unit)} ago`
		: `${plural(rel.count, rel.unit)} from now`;
}

function datePhrase(op: string, value: Value, format: Format = operandText): string {
	if (op === 'between' && Array.isArray(value) && value.length === 2)
		return `between ${dateEnd(value[0], format)} and ${dateEnd(value[1], format)}`;
	const rel = relOf(value);
	if (rel && rel.count === 0) {
		// No offset is today itself, whichever sign it was written with.
		const words = FUTURE_OPERATOR_WORDS[op] ?? OPERATOR_LABELS[op] ?? op;
		return `${words ? `${words} ` : ''}today`;
	}
	if (rel && rel.past) {
		const span = plural(rel.count, rel.unit);
		if (op === '>' || op === '>=')
			return rel.count === 1 ? `in the last ${rel.unit}` : `in the last ${span}`;
		if (op === '<' || op === '<=') return `more than ${span} ago`;
		return `${span} ago`;
	}
	if (rel) {
		const words = FUTURE_OPERATOR_WORDS[op] ?? OPERATOR_LABELS[op] ?? op;
		return `${words ? `${words} ` : ''}${plural(rel.count, rel.unit)} from now`;
	}
	const words = DATE_OPERATOR_WORDS[op] ?? OPERATOR_LABELS[op] ?? op;
	return `${words} ${valueText(op, value, format)}`.trim();
}

const TAG_MODES = { any: 'any of', all: 'all of', none: 'none of' } as const;

function listText(items: unknown): string {
	return Array.isArray(items) ? items.map(String).join(', ') : '';
}

const MEDIA_WORDS = { image: 'an image', document: 'a document' } as const;
const GONE = 'a collection that no longer exists';

/** A set's key as words, for a set no item type names any more: "receipt-scans" is "Receipt scans". */
function humaniseKey(key: string): string {
	const words = key.replace(/[-_]+/g, ' ');
	return words.charAt(0).toUpperCase() + words.slice(1);
}

function describeMedia(c: Extract<Condition, { kind: 'media' }>, lookup: SummaryLookup): string {
	const type = c.type === 'image' || c.type === 'document' ? c.type : null;
	const where = c.field ? ` in ${lookup.mediaSetLabel?.(c.field) ?? humaniseKey(c.field)}` : '';
	// "the cover" is one file, so it reads as "a cover"; the rest as "media other than the cover".
	if (c.cover === true) return `${c.mode === 'none' ? 'Has no' : 'Has a'} cover${where}`;
	const what = type ? MEDIA_WORDS[type] : 'media';
	const other = c.cover === false ? ' other than the cover' : '';
	if (c.mode === 'none') return `Has no ${type ?? 'media'}${other}${where}`;
	return `Has ${what}${other}${where}`;
}

function describeSourceLink(
	c: Extract<Condition, { kind: 'source_link' }>,
	lookup: SummaryLookup
): string {
	const none = c.mode === 'none';
	if (c.every) return none ? 'Missing a source its type uses' : 'Linked to every source it can be';
	const keys = Array.isArray(c.in) ? c.in : [];
	if (keys.length === 0) return none ? 'Not linked to any source' : 'Linked to a source';
	const names = keys.map((key) => safe(() => lookup.sourceLabel?.(key)) ?? key);
	return `${none ? 'Not linked' : 'Linked'} to ${names.join(' or ')}`;
}

function describeCollection(
	c: Extract<Condition, { kind: 'collection' }>,
	lookup: SummaryLookup
): string {
	if (c.in === undefined) return c.mode === 'none' ? 'Not in any collection' : 'In a collection';
	const ids = Array.isArray(c.in) ? c.in : [];
	const names = ids.map((id) => {
		const name = safe(() => lookup.collectionName?.(id));
		return name === undefined ? 'a collection' : (name ?? GONE);
	});
	const none = c.mode === 'none';
	if (names.length === 1) return `${none ? 'Not in' : 'In'} ${names[0]}`;
	return `In ${none ? 'none' : 'any'} of ${names.join(', ')}`;
}

const GROUP_WORDS = { and: 'All of', or: 'Any of', not: 'Not' } as const;

/** A group on one line: a lone condition as it is, otherwise "Any of: a; b". */
export function describeGroup(group: Group, lookup: SummaryLookup): string {
	const texts = group.children.map((child) =>
		isGroup(child) ? describeGroup(child, lookup) : describe(child, lookup)
	);
	if (group.op === 'and' && texts.length === 1) return texts[0];
	return `${GROUP_WORDS[group.op] ?? 'Any of'}: ${texts.join('; ')}`;
}

/** "via Directed by": the label that reads right for the direction asked about. */
function relationshipText(
	c: Extract<Condition, { kind: 'connection' }>,
	lookup: SummaryLookup
): { via: string; directionNote: string } {
	const note =
		c.direction === 'out' ? ' from this item' : c.direction === 'in' ? ' to this item' : '';
	if (!c.relationship) return { via: '', directionNote: note };
	const info = safe(() => lookup.relationship?.(c.relationship ?? ''));
	if (info === undefined) return { via: ' via a connection type', directionNote: note };
	if (info === null)
		return { via: ' via a connection type that no longer exists', directionNote: '' };
	if (!info.directional) return { via: ` via ${info.label}`, directionNote: '' };
	if (c.direction === 'in' && info.reverse_label)
		return { via: ` via ${info.reverse_label}`, directionNote: '' };
	return { via: ` via ${info.label}`, directionNote: note };
}

/** ", at any depth" for the longest reach, ", up to 3 steps" for the others. */
function depthText(depth: number | undefined): string {
	if (depth === undefined || depth <= 1) return '';
	return depth >= MAX_CONNECTION_DEPTH ? ', at any depth' : `, up to ${depth} steps`;
}

const COUNT_WORDS = { gte: 'at least', lte: 'at most', eq: 'exactly' } as const;

/** "at least 2 connections" or "at least 2 connections to the same item". */
function countText(c: Extract<Condition, { kind: 'connection' }>): string {
	if (c.count === undefined) return '';
	const words = COUNT_WORDS[c.count_op ?? 'gte'];
	const noun = c.count === 1 ? 'connection' : 'connections';
	return `${words} ${c.count} ${noun}${c.same ? ' to the same item' : ''}`;
}

function describeConnection(
	c: Extract<Condition, { kind: 'connection' }>,
	lookup: SummaryLookup
): string {
	const { via, directionNote } = relationshipText(c, lookup);
	const inner = safe(() => lookup.forConnection?.(c.relationship ?? '')) ?? lookup;
	const details = c.details ? ` with ${describeGroup(c.details, inner)}` : '';
	const counted = countText(c);
	if (c.mode === 'to') {
		const name = safe(() => lookup.itemName?.(c.item ?? ''));
		const who = name === undefined ? 'an item' : (name ?? 'an item that no longer exists');
		const lead = counted ? `Has ${counted} to ${who}` : `Connected to ${who}`;
		return `${lead}${via}${directionNote}${depthText(c.depth)}${details}`;
	}
	if (counted) {
		const head = `Has ${counted}${via}${directionNote}${details}`;
		return c.where ? `${head} where ${describeGroup(c.where, lookup)}` : head;
	}
	const head = `${c.mode === 'none' ? 'Has no' : 'Has a'} linked item${via}${directionNote}${depthText(c.depth)}${details}`;
	return c.where ? `${head} where ${describeGroup(c.where, lookup)}` : head;
}

const DATE_VERBS = { created: 'Added', updated: 'Changed', edited: 'Edited by you' } as const;

function describe(c: Condition, lookup: SummaryLookup): string {
	switch (c.kind) {
		case 'field':
			return describeField(c, lookup);
		case 'date':
			return `${DATE_VERBS[c.on]} ${datePhrase(c.op, c.value)}`;
		case 'text':
			return `Contains “${c.q ?? ''}”`;
		case 'description':
		case 'name': {
			const subject = c.kind === 'name' ? 'Name' : 'Description';
			const op = OPERATOR_LABELS[c.op] ?? c.op;
			return operatorTakesValue(c.op) ? `${subject} ${op} “${c.value ?? ''}”` : `${subject} ${op}`;
		}
		case 'media':
			return describeMedia(c, lookup);
		case 'source_picture':
			return c.mode === 'none' ? 'No source has a picture for it' : 'A source has a picture for it';
		case 'source_link':
			return describeSourceLink(c, lookup);
		case 'required':
			return 'A required field is not filled in';
		case 'collection':
			return describeCollection(c, lookup);
		case 'connection':
			return describeConnection(c, lookup);
		case 'favourite':
			return c.value ? 'Is a favourite' : 'Is not a favourite';
		case 'tag': {
			const mode = TAG_MODES[c.mode] ?? TAG_MODES.any;
			return `Tag is ${mode} ${listText(c.tags)}`.trim();
		}
		case 'type': {
			const none = c.mode === 'none';
			if (c.in === undefined) return none ? 'Has no item type' : 'Has an item type';
			const labels = (Array.isArray(c.in) ? c.in : []).map((slug) => lookup.typeLabel(slug));
			const last = labels.pop();
			if (last === undefined) return 'Type is any';
			return `Type is ${none ? 'not ' : ''}${labels.length ? `${labels.join(', ')} or ` : ''}${last}`;
		}
		default:
			return 'Unknown filter';
	}
}

/** One-line description of a condition for a chip. Never throws. */
export function describeCondition(c: Condition, lookup: SummaryLookup): string {
	try {
		return describe(c, lookup);
	} catch {
		return 'Unreadable filter';
	}
}
