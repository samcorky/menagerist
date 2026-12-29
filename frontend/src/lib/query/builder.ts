import { familyLabel, subtypesOf } from '$lib/edge-types';
import { decodeQuery, encodeQuery } from './codec';
import {
	buildCatalogue,
	detailCatalogue,
	findField,
	findItemField,
	findSavedField,
	ITEM_FIELDS_CAP,
	itemFieldGroup,
	itemFieldInfo,
	itemFieldSubject,
	parseItemFieldSubject,
	parseSavedFieldSubject,
	SAVED_FIELDS_CAP,
	SAVED_FIELDS_LABEL,
	savedFieldInfos,
	savedFieldSubject,
	type Catalogue,
	type FieldInfo
} from './fields';
import type { ComboboxItem } from '$lib/components/ui/combobox/combobox';
import {
	LIST_OPERATORS,
	OPERATOR_LABELS,
	operatorsForCondition,
	operatorsForKind,
	operatorTakesValue
} from './operators';
import { isAreaValue, isBoxValue, isNearValue, isPoint } from './place';
import { describeCondition, type SummaryLookup } from './summary';
import { pathKey } from './warnings';
import {
	FAR_END,
	isGroup,
	MAX_COLLECTION_IDS,
	MAX_CONNECTION_COUNT,
	MAX_CONNECTION_DEPTH,
	MAX_TEXT_LENGTH,
	type Condition,
	type Group,
	type MediaType,
	type SourceLinkCondition,
	type Node,
	type Operand,
	type Path,
	type Query,
	type SortKey,
	type Value
} from './types';

/*
 * Pure helpers behind the filter builder. The builder edits a draft tree that may hold
 * unfinished rows (no field chosen yet, a value still being typed); `applyDraft` drops those
 * so only conditions the server can run reach the URL.
 */

type FieldCondition = Extract<Condition, { kind: 'field' }>;

export { itemFieldSubject, parseItemFieldSubject };
type DateCondition = Extract<Condition, { kind: 'date' }>;

export type Subject =
	| 'blank'
	| 'text'
	| 'type'
	| 'favourite'
	| 'tag'
	| 'created'
	| 'updated'
	| 'edited'
	| 'collection'
	| 'connection'
	| 'media'
	| 'source_picture'
	| 'source_link'
	| 'required'
	| 'name'
	| 'description';

const SUBJECT_LABELS: Record<Exclude<Subject, 'blank'>, string> = {
	type: 'Type',
	favourite: 'Favourite',
	tag: 'Tags',
	created: 'Added',
	updated: 'Changed',
	edited: 'Edited by you',
	text: 'Text',
	collection: 'In collection',
	connection: 'Connection',
	media: 'Media',
	source_picture: 'Source picture',
	source_link: 'Linked source',
	required: 'Required fields',
	name: 'Name',
	description: 'Description'
};

const CONTENT_SUBJECTS: ReadonlySet<string> = new Set([
	'collection',
	'connection',
	'media',
	'source_picture',
	'source_link',
	'required',
	'name',
	'description'
]);

export const GENERAL_SUBJECTS = (
	Object.keys(SUBJECT_LABELS) as (keyof typeof SUBJECT_LABELS)[]
).map((value) => ({
	value,
	label: SUBJECT_LABELS[value],
	group: CONTENT_SUBJECTS.has(value) ? 'Content' : 'Any item'
}));

/** What a connections filter can ask about besides a connection type's fields. */
const CONNECTION_SUBJECTS: Partial<Record<Subject, string>> = {
	text: 'Text',
	type: 'Connection type'
};

/** The general subjects a condition row offers: all of an item's, or a connection's few. */
export function generalSubjects(scope: 'items' | 'connections' | 'linked' = 'items') {
	if (scope !== 'connections') return GENERAL_SUBJECTS;
	return GENERAL_SUBJECTS.filter((s) => s.value in CONNECTION_SUBJECTS).map((s) => ({
		...s,
		label: CONNECTION_SUBJECTS[s.value as Subject] ?? s.label,
		group: 'Connection'
	}));
}

export function fieldSubject(type: string, key: string, subKey?: string): string {
	return `field:${JSON.stringify([type, key, subKey ?? null])}`;
}

export function parseFieldSubject(
	subject: string
): { type: string; key: string; subKey?: string } | null {
	if (!subject.startsWith('field:')) return null;
	try {
		const parsed: unknown = JSON.parse(subject.slice('field:'.length));
		if (!Array.isArray(parsed) || typeof parsed[0] !== 'string' || typeof parsed[1] !== 'string')
			return null;
		return typeof parsed[2] === 'string'
			? { type: parsed[0], key: parsed[1], subKey: parsed[2] }
			: { type: parsed[0], key: parsed[1] };
	} catch {
		return null;
	}
}

/** A row whose subject has not been chosen yet. Never sent. */
export function blankCondition(): Condition {
	return { kind: 'field', type: '', key: '', op: '' };
}

export function isBlank(c: Condition): boolean {
	return c.kind === 'field' && c.type === '' && c.key === '';
}

export function subjectOf(c: Condition): string {
	switch (c.kind) {
		case 'field':
			if (isBlank(c)) return 'blank';
			if (c.origin !== undefined) return savedFieldSubject(c.origin, c.sub_key);
			return c.field_kind !== undefined
				? itemFieldSubject(c.field_kind, c.key ?? '')
				: fieldSubject(c.type ?? '', c.key ?? '', c.sub_key);
		case 'date':
			return c.on;
		default:
			return c.kind;
	}
}

/** The field a row is about. A field on any item type is read from the row's own kind. */
export function fieldOf(c: Condition, catalogue: Catalogue): FieldInfo | undefined {
	if (c.kind !== 'field' || isBlank(c)) return undefined;
	if (c.origin !== undefined) return findSavedField(catalogue, c.origin, c.sub_key);
	if (c.field_kind !== undefined) return itemFieldInfo(catalogue, c.field_kind, c.key ?? '');
	return findField(catalogue, c.type ?? '', c.key ?? '', c.sub_key);
}

const LAST_30_DAYS = { rel: '-30d' };

/** A fresh condition for a subject: the first operator and no value yet. */
export function conditionFor(subject: string, catalogue: Catalogue): Condition {
	switch (subject) {
		case 'text':
			return { kind: 'text', q: '' };
		case 'type':
			return { kind: 'type', in: [] };
		case 'favourite':
			return { kind: 'favourite', value: true };
		case 'tag':
			return { kind: 'tag', mode: 'any', tags: [] };
		case 'description':
			return { kind: 'description', op: '~', value: '' };
		case 'name':
			return { kind: 'name', op: '~', value: '' };
		case 'media':
			return { kind: 'media', mode: 'has' };
		case 'source_picture':
			return { kind: 'source_picture', mode: 'has' };
		case 'source_link':
			return { kind: 'source_link', mode: 'has' };
		case 'required':
			return { kind: 'required', mode: 'missing' };
		case 'collection':
			return { kind: 'collection', mode: 'any', in: [] };
		case 'connection':
			return { kind: 'connection', mode: 'exists' };
		case 'created':
		case 'updated':
		case 'edited':
			return { kind: 'date', on: subject, op: '>=', value: LAST_30_DAYS };
	}
	const item = parseItemFieldSubject(subject);
	if (item) {
		return operatorsForKind(item.kind).length > 0
			? { kind: 'field', field_kind: item.kind, key: item.key, op: operatorsForKind(item.kind)[0] }
			: blankCondition();
	}
	const saved = parseSavedFieldSubject(subject);
	if (saved) {
		const field = findSavedField(catalogue, saved.origin, saved.subKey);
		if (!field) return blankCondition();
		const out: FieldCondition = {
			kind: 'field',
			origin: saved.origin,
			op: operatorsForKind(field.kind)[0] ?? '='
		};
		if (saved.subKey) out.sub_key = saved.subKey;
		return out;
	}
	const ref = parseFieldSubject(subject);
	const field = ref ? findField(catalogue, ref.type, ref.key, ref.subKey) : undefined;
	if (!ref || !field) return blankCondition();
	const out: FieldCondition = {
		kind: 'field',
		type: ref.type,
		key: ref.key,
		op: operatorsForKind(field.kind)[0] ?? '='
	};
	if (ref.subKey) out.sub_key = ref.subKey;
	return out;
}

/** Change what a row is about. A different subject or kind resets the operator and value. */
export function withSubject(c: Condition, subject: string, catalogue: Catalogue): Condition {
	if (subject === subjectOf(c)) return c;
	return conditionFor(subject, catalogue);
}

export type ValueShape =
	'none' | 'single' | 'range' | 'multi' | 'list' | 'boolean' | 'near' | 'box' | 'area';

const TEXT_KINDS = new Set(['text', 'url', 'email', 'phone', 'longtext']);

/** Which value input a field condition needs. */
export function valueShape(kind: string, op: string): ValueShape {
	if (!operatorTakesValue(op)) return 'none';
	if (op === 'between') return 'range';
	if (LIST_OPERATORS.has(op)) return TEXT_KINDS.has(kind) ? 'list' : 'multi';
	if (op === 'has') return 'multi';
	if (op === 'near') return 'near';
	if (op === 'within') return 'box';
	if (op === 'in_area') return 'area';
	if (kind === 'boolean') return 'boolean';
	return 'single';
}

export const DATE_OPERATORS = ['>=', '<=', '=', '>', '<', 'between'] as const;

const DATE_LABELS: Record<string, string> = {
	'=': 'is on',
	'!=': 'is not on',
	'>': 'is after',
	'>=': 'is on or after',
	'<': 'is before',
	'<=': 'is on or before',
	between: 'is between'
};

export function operatorLabel(kind: string, op: string): string {
	if (kind === 'location') {
		if (op === 'empty') return 'is not set';
		if (op === 'not_empty') return 'is set';
	}
	if (kind === 'date' || kind === 'partialdate')
		return DATE_LABELS[op] ?? OPERATOR_LABELS[op] ?? op;
	return OPERATOR_LABELS[op] ?? op;
}

export const MEDIA_MODES = [
	{ value: 'has', label: 'has' },
	{ value: 'none', label: 'has no' }
] as const;

/** The two ways a linked-source row reads. */
/** The one thing a required-fields row can say. */
export const REQUIRED_MODES = [{ value: 'missing', label: 'Are not all filled in' }] as const;

export const LINK_MODES = [
	{ value: 'has', label: 'is' },
	{ value: 'none', label: 'is not' }
] as const;

/** Which sources a linked-source row asks about, as one choice in a list. */
export const EVERY_SOURCE = '*every';
export const CHOSEN_SOURCES = '*chosen';

export function sourceChoice(c: SourceLinkCondition): string {
	if (c.every) return EVERY_SOURCE;
	if (!c.in) return '';
	return c.in.length === 1 ? c.in[0] : CHOSEN_SOURCES;
}

/** A linked-source row after choosing from the list; several chosen elsewhere are kept. */
export function withSourceChoice(c: Condition, choice: string): Condition {
	if (c.kind !== 'source_link' || choice === CHOSEN_SOURCES) return c;
	const base = { kind: 'source_link', mode: c.mode } as const;
	if (choice === EVERY_SOURCE) return { ...base, every: true };
	return choice ? { ...base, in: [choice] } : base;
}

/** What kind of media a media row asks about; `any` leaves out the condition's `type`. */
export const MEDIA_TYPES = [
	{ value: 'any', label: 'media' },
	{ value: 'image', label: 'an image' },
	{ value: 'document', label: 'a document' }
] as const;

export const COLLECTION_MODES = [
	{ value: 'any', label: 'is in any of' },
	{ value: 'none', label: 'is in none of' },
	{ value: 'anywhere', label: 'is in a collection' },
	{ value: 'nowhere', label: 'is in no collection' }
] as const;

export const TYPE_MODES = [
	{ value: 'any', label: 'is one of' },
	{ value: 'none', label: 'is not one of' },
	{ value: 'typed', label: 'has an item type' },
	{ value: 'untyped', label: 'has no item type' }
] as const;

/** Whether a type or collection condition names no list, so means every type or collection. */
export function namesEvery(c: Condition): boolean {
	return (c.kind === 'type' || c.kind === 'collection') && c.in === undefined;
}

/** The operator select's value for a collection row: its mode, or `anywhere` / `nowhere`. */
export function collectionOperator(c: Extract<Condition, { kind: 'collection' }>): string {
	if (c.in !== undefined) return c.mode;
	return c.mode === 'none' ? 'nowhere' : 'anywhere';
}

/** A collection row after choosing one of `COLLECTION_MODES`; a list is kept when there is one. */
export function withCollectionOperator(c: Condition, operator: string): Condition {
	if (c.kind !== 'collection') return c;
	if (operator === 'anywhere' || operator === 'nowhere') {
		return { kind: 'collection', mode: operator === 'nowhere' ? 'none' : 'any' };
	}
	return { kind: 'collection', mode: operator === 'none' ? 'none' : 'any', in: c.in ?? [] };
}

/** The operator select's value for a type row. */
export function typeOperator(c: Extract<Condition, { kind: 'type' }>): string {
	const none = c.mode === 'none';
	if (c.in !== undefined) return none ? 'none' : 'any';
	return none ? 'untyped' : 'typed';
}

/** A type row after choosing one of `TYPE_MODES`; a list is kept when there is one. */
export function withTypeOperator(c: Condition, operator: string): Condition {
	if (c.kind !== 'type') return c;
	if (operator === 'typed') return { kind: 'type' };
	if (operator === 'untyped') return { kind: 'type', mode: 'none' };
	const list = c.in ?? [];
	return operator === 'none'
		? { kind: 'type', mode: 'none', in: list }
		: { kind: 'type', in: list };
}

export function withMediaMode(c: Condition, mode: 'has' | 'none'): Condition {
	return c.kind === 'media' || c.kind === 'source_picture' || c.kind === 'source_link'
		? { ...c, mode }
		: c;
}

/** Narrow a media row to images or documents; null means any media. */
export function withMediaType(c: Condition, type: MediaType | null): Condition {
	if (c.kind !== 'media') return c;
	const { type: _old, ...rest } = c;
	return type === null ? rest : { ...rest, type };
}

/** Narrow a media row to the cover (true), to the other files (false), or to any file (null). */
export function withMediaCover(c: Condition, cover: boolean | null): Condition {
	if (c.kind !== 'media') return c;
	const { cover: _old, ...rest } = c;
	return cover === null ? rest : { ...rest, cover };
}

/** Narrow a media row to one set of an item's media (a media field's key); null means any. */
export function withMediaSet(c: Condition, field: string | null): Condition {
	if (c.kind !== 'media') return c;
	const { field: _old, ...rest } = c;
	return field === null ? rest : { ...rest, field };
}

export const CONNECTION_MODES = [
	{ value: 'exists', label: 'Has a connection' },
	{ value: 'none', label: 'Has no connection' },
	{ value: 'to', label: 'Is connected to' }
] as const;

export const ANY_RELATIONSHIP_LABEL = 'Any connection';

/** The relationship types a connection row can name (the fields of an edge type it needs). */
export type RelationshipChoice = {
	slug: string;
	label: string;
	reverse_label: string | null;
	directional: boolean;
	parent?: string | null;
	attributes_schema?: Record<string, unknown> | null;
	effective_schema?: Record<string, unknown> | null;
	/** The item types allowed at each end, a parent's included; empty allows any. */
	effective_source_types?: string[] | null;
	effective_target_types?: string[] | null;
};

/** An item the "Is connected to" picker can offer. */
export type ItemChoice = { id: string; name: string; type: string | null };

type ConnectionRow = Extract<Condition, { kind: 'connection' }>;

/**
 * Change a connection row's mode. `to` needs an item and takes no far-end filter; the others
 * take a filter and no item.
 */
export function withConnectionMode(c: Condition, mode: ConnectionRow['mode']): Condition {
	if (c.kind !== 'connection' || c.mode === mode) return c;
	const { item: _item, where: _where, ...kept } = c;
	// An absent connection is not counted, and a connection to one item is not "the same item".
	if (mode === 'none') {
		const { count: _count, count_op: _op, same: _same, ...uncounted } = kept;
		return { ...uncounted, mode, ...(c.where ? { where: c.where } : {}) };
	}
	if (mode === 'to') {
		const { same: _same, ...single } = kept;
		return { ...single, mode };
	}
	return { ...kept, mode, ...(c.where ? { where: c.where } : {}) };
}

/** How a row counts its connections; no count means any number, one or more. */
export const COUNT_CHOICES = [
	{ value: '', label: 'Any number' },
	{ value: 'gte', label: 'At least' },
	{ value: 'lte', label: 'At most' },
	{ value: 'eq', label: 'Exactly' }
] as const;

/** Whether a row can be counted: one step away, and a connection that is there. */
export function canCountConnections(c: Condition): boolean {
	return c.kind === 'connection' && c.mode !== 'none' && (c.depth ?? 1) === 1;
}

/** Choose how connections are compared; none clears the count and its same-item choice. */
export function withConnectionCountOp(c: Condition, op: '' | 'gte' | 'lte' | 'eq'): Condition {
	if (c.kind !== 'connection') return c;
	const { count_op: _op, ...rest } = c;
	if (op === '') {
		const { count: _count, same: _same, ...plain } = rest;
		return plain;
	}
	return { ...rest, count: c.count ?? 1, count_op: op };
}

/** Set the number counted, kept whole and within the limits; "the same item" needs one. */
export function withConnectionCount(c: Condition, count: number): Condition {
	if (c.kind !== 'connection' || c.count === undefined) return c;
	const whole = Math.min(MAX_CONNECTION_COUNT, Math.max(0, Math.trunc(count) || 0));
	return { ...c, count: c.same ? Math.max(1, whole) : whole };
}

/** Count per linked item (some one item connected that many times), or in all. */
export function withConnectionSame(c: Condition, same: boolean): Condition {
	if (c.kind !== 'connection' || c.count === undefined) return c;
	const { same: _same, ...rest } = c;
	return same ? { ...rest, count: Math.max(1, c.count), same: true } : rest;
}

/** Name a relationship (null for any); a non-directional one drops the direction. */
export function withConnectionRelationship(
	c: Condition,
	relationship: RelationshipChoice | null
): Condition {
	if (c.kind !== 'connection') return c;
	const { relationship: _old, direction, depth: _depth, details: _details, ...rest } = c;
	if (!relationship) return direction === undefined ? rest : { ...rest, direction };
	if (!relationship.directional || direction === undefined)
		return { ...rest, relationship: relationship.slug };
	return {
		...rest,
		relationship: relationship.slug,
		direction,
		...(c.depth === undefined ? {} : { depth: c.depth })
	};
}

/** `any` leaves out the condition's `direction`. */
export function withConnectionDirection(c: Condition, direction: 'out' | 'in' | 'any'): Condition {
	if (c.kind !== 'connection') return c;
	const { direction: _old, depth: _depth, ...rest } = c;
	if (direction === 'any') return rest;
	return { ...rest, direction, ...(c.depth === undefined ? {} : { depth: c.depth }) };
}

/** How far a connection row follows its relationship. */
export const DEPTH_CHOICES = [
	{ value: 1, label: 'Directly linked' },
	{ value: MAX_CONNECTION_DEPTH, label: 'Any depth' }
] as const;

/** Whether the row can reach through several steps: a directional relationship, one way. */
export function canChooseDepth(
	c: Condition,
	relationship: RelationshipChoice | null | undefined
): boolean {
	return (
		c.kind === 'connection' &&
		!!relationship?.directional &&
		(c.direction === 'out' || c.direction === 'in')
	);
}

/** Set how many steps a row follows; one step (the default) leaves the key out. */
export function withConnectionDepth(c: Condition, depth: number): Condition {
	if (c.kind !== 'connection') return c;
	const { depth: _old, ...rest } = c;
	if (depth <= 1) return rest;
	// A connection's own fields can only be filtered, and connections counted, one step away.
	const { details: _details, count: _count, count_op: _op, same: _same, ...bare } = rest;
	return { ...bare, depth };
}

export function withConnectionItem(c: Condition, item: string): Condition {
	return c.kind === 'connection' ? { ...c, item } : c;
}

/** Replace the conditions on the connection's own fields; with none, the key goes. */
export function withDetails(c: Condition, children: Group['children']): Condition {
	if (c.kind !== 'connection') return c;
	const { details, ...rest } = c;
	return children.length > 0 ? { ...rest, details: { op: details?.op ?? 'and', children } } : rest;
}

/** Start (or, with null, drop) the filter on the linked item. */
export function withConnectionFilter(c: Condition, on: boolean): Condition {
	if (c.kind !== 'connection') return c;
	const { where: _old, ...rest } = c;
	return on ? { ...rest, where: { op: 'and', children: [blankCondition()] } } : rest;
}

/** The direction choices; none for a relationship that has no direction. */
export function directionChoices(
	relationship: RelationshipChoice | null | undefined
): { value: 'any' | 'out' | 'in'; label: string }[] {
	if (relationship && !relationship.directional) return [];
	return [
		{ value: 'any', label: 'Either way' },
		{ value: 'out', label: 'From this item' },
		{ value: 'in', label: 'To this item' }
	];
}

/**
 * A relationship's option text: its label, and the reverse label when it has one. Among `all`,
 * a subtype is named after its parent, and a parent says that it covers its subtypes.
 */
export function relationshipOptionLabel(
	r: RelationshipChoice,
	all: readonly RelationshipChoice[] = []
): string {
	const name = familyLabel(r, all);
	const both = r.directional && r.reverse_label ? `${name} / ${r.reverse_label}` : name;
	return subtypesOf(r.slug, all).length > 0 ? `${both} (and its subtypes)` : both;
}

/**
 * A relationship as a condition on it behaves: naming a parent covers its subtypes, so it
 * has a direction to choose where any of the family has one.
 */
export function withFamilyDirection(
	r: RelationshipChoice | null,
	all: readonly RelationshipChoice[]
): RelationshipChoice | null {
	if (!r || r.directional || !subtypesOf(r.slug, all).some((s) => s.directional)) return r;
	return { ...r, directional: true };
}

export function withCollectionMode(c: Condition, mode: 'any' | 'none'): Condition {
	return c.kind === 'collection' ? { ...c, mode } : c;
}

/** Set the collections a row names: duplicates dropped, at most 50 kept. */
export function withCollectionIds(c: Condition, ids: readonly string[]): Condition {
	if (c.kind !== 'collection') return c;
	return { ...c, in: [...new Set(ids)].slice(0, MAX_COLLECTION_IDS) };
}

export const TAG_MODES = [
	{ value: 'any', label: 'has any of' },
	{ value: 'all', label: 'has all of' },
	{ value: 'none', label: 'has none of' }
] as const;

function emptyValueFor(shape: ValueShape): Value | undefined {
	if (shape === 'range') return ['', ''];
	if (shape === 'multi' || shape === 'list') return [];
	return undefined;
}

/** Change a field or date condition's operator, keeping the value when its shape still fits. */
export function withOperator(c: Condition, op: string, catalogue: Catalogue): Condition {
	if (c.kind === 'description' || c.kind === 'name') {
		if (op === c.op || !operatorsForCondition(c.kind).includes(op)) return c;
		if (!operatorTakesValue(op)) return { kind: c.kind, op } as Condition;
		return { kind: c.kind, op, value: c.value ?? '' } as Condition;
	}
	if (c.kind === 'date') {
		const wasRange = c.op === 'between';
		const isRange = op === 'between';
		if (wasRange === isRange) return { ...c, op };
		return { ...c, op, value: isRange ? ['', ''] : LAST_30_DAYS };
	}
	if (c.kind !== 'field' || isBlank(c)) return c;
	const kind = fieldOf(c, catalogue)?.kind ?? '';
	const before = valueShape(kind, c.op);
	const after = valueShape(kind, op);
	const { value: _old, ...rest } = c;
	const next: FieldCondition = { ...rest, op };
	if (after === 'none') return next;
	const value = before === after ? c.value : emptyValueFor(after);
	if (value !== undefined) next.value = value;
	return next;
}

function isRec(value: unknown): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isRef(value: unknown): value is { ref: string } {
	return isRec(value) && typeof value.ref === 'string';
}

export function isRel(value: unknown): value is { rel: string } {
	return isRec(value) && typeof value.rel === 'string';
}

const NUMERIC = /^-?\d+(\.\d+)?$/;
const NUMBER_KINDS = new Set(['number', 'rating', 'duration']);

/** A field widget's output as a query operand; undefined when the input is empty. */
export function fromWidget(kind: string, raw: unknown): Operand | undefined {
	if (raw === undefined || raw === null || raw === '') return undefined;
	if (NUMBER_KINDS.has(kind)) {
		if (typeof raw === 'number') return raw;
		const text = String(raw).trim();
		return NUMERIC.test(text) ? Number(text) : text;
	}
	if (kind === 'money') {
		if (!isRec(raw)) return undefined;
		const amount = raw.value === undefined || raw.value === null ? '' : String(raw.value).trim();
		const currency = typeof raw.currency === 'string' ? raw.currency : '';
		if (amount === '' && currency === '') return undefined;
		return { value: NUMERIC.test(amount) ? Number(amount) : Number.NaN, currency };
	}
	if (kind === 'boolean') {
		if (raw === true || raw === 'true') return true;
		if (raw === false || raw === 'false') return false;
		return undefined;
	}
	return typeof raw === 'string' ? raw : String(raw);
}

/** Convert stored operands back into widget-friendly values. */
export function toWidget(kind: string, operand: unknown): unknown {
	if (kind === 'money') {
		if (!isRec(operand)) return {};
		return {
			value:
				typeof operand.value === 'number' && Number.isFinite(operand.value)
					? String(operand.value)
					: '',
			currency: typeof operand.currency === 'string' ? operand.currency : ''
		};
	}
	if (typeof operand === 'number') return Number.isFinite(operand) ? String(operand) : '';
	if (typeof operand === 'string') return operand;
	if (typeof operand === 'boolean') return String(operand);
	return '';
}

const RELATIVE = /^[+-]?\d{1,3}[dwmy]$/;
const ISO_DATE = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
const PARTIAL_DATE = /^\d{4}(-\d{2}(-\d{2})?)?$/;

export type RelativeUnit = 'd' | 'w' | 'm' | 'y';
/** A unit with its direction: `-d` is "days ago", `+d` is "days from now". */
export type RelativeMode = `${'-' | '+'}${RelativeUnit}`;

const UNIT_WORDS: Record<RelativeUnit, string> = { d: 'days', w: 'weeks', m: 'months', y: 'years' };

export const RELATIVE_MODES: { value: RelativeMode; label: string }[] = [
	...(['d', 'w', 'm', 'y'] as const).map((u) => ({
		value: `-${u}` as RelativeMode,
		label: `${UNIT_WORDS[u]} ago`
	})),
	...(['d', 'w', 'm', 'y'] as const).map((u) => ({
		value: `+${u}` as RelativeMode,
		label: `${UNIT_WORDS[u]} from now`
	}))
];

/**
 * The parts of a `{rel}` draft for the "N units ago / from now" inputs. No sign, or `+`, is a
 * future offset, as on the server.
 */
export function relativeParts(operand: unknown): { count: string; mode: RelativeMode } {
	const rel = isRel(operand) ? operand.rel : '';
	const match = /^([+-]?)(.*?)([dwmy])?$/.exec(rel);
	const unit = (match?.[3] as RelativeUnit | undefined) ?? 'd';
	const sign = match?.[1] === '-' || rel === '' ? '-' : '+';
	return { count: match?.[2] ?? '', mode: `${sign}${unit}` };
}

export function relative(count: string, mode: RelativeMode): { rel: string } {
	return { rel: `${mode[0]}${count.trim()}${mode[1]}` };
}

function isValidDate(value: string): boolean {
	if (!ISO_DATE.test(value)) return false;
	return !Number.isNaN(new Date(`${value}T00:00:00Z`).getTime());
}

const MISSING: Record<string, string> = {
	rating: 'Choose a number of stars.',
	choice: 'Choose a value.',
	multichoice: 'Choose a value.',
	date: 'Choose a date.',
	boolean: 'Choose yes or no.'
};

/** Why one operand does not fit a field kind, or null when it does. */
export function operandProblem(kind: string, operand: unknown): string | null {
	if (operand === undefined || operand === null || operand === '')
		return MISSING[kind] ?? 'Enter a value.';
	if (isRef(operand)) return operand.ref ? null : 'Choose a field to compare with.';
	if (isRel(operand)) {
		if (kind !== 'date' && kind !== 'partialdate') return 'Enter a value.';
		return RELATIVE.test(operand.rel)
			? null
			: 'Enter a whole number of days, weeks, months or years (up to 999).';
	}
	switch (kind) {
		case 'number':
			return typeof operand === 'number' && Number.isFinite(operand) ? null : 'Enter a number.';
		case 'duration':
			return typeof operand === 'number' && Number.isFinite(operand) && operand >= 0
				? null
				: 'Enter a duration such as 45:00, 1:30:00 or 1h 30m.';
		case 'rating':
			return typeof operand === 'number' && Number.isFinite(operand)
				? null
				: 'Choose a number of stars.';
		case 'money':
			return isRec(operand) &&
				typeof operand.value === 'number' &&
				Number.isFinite(operand.value) &&
				typeof operand.currency === 'string' &&
				operand.currency !== ''
				? null
				: 'Enter an amount and a currency.';
		case 'date':
			return typeof operand === 'string' && isValidDate(operand) ? null : 'Choose a date.';
		case 'partialdate':
			return typeof operand === 'string' && PARTIAL_DATE.test(operand)
				? null
				: 'Enter a year, a year and month, or a full date: 1973, 1973-03 or 1973-03-14.';
		case 'boolean':
			return typeof operand === 'boolean' ? null : 'Choose yes or no.';
		default:
			return typeof operand === 'string' ? null : 'Enter a value.';
	}
}

function valueProblem(kind: string, op: string, value: unknown): string | null {
	const shape = valueShape(kind, op);
	if (shape === 'none') return null;
	if (shape === 'near') {
		return isNearValue(value) ? null : 'Add a position and a distance.';
	}
	if (shape === 'box') {
		return isBoxValue(value)
			? null
			: 'Give all four edges, with the south one no farther north than the north one.';
	}
	if (shape === 'area') {
		return isAreaValue(value) ? null : 'Choose an area.';
	}
	if (shape === 'range') {
		if (!Array.isArray(value) || value.length !== 2) return 'Enter both ends of the range.';
		return operandProblem(kind, value[0]) ?? operandProblem(kind, value[1]);
	}
	if (shape === 'multi' || shape === 'list') {
		const list = Array.isArray(value) ? value : value === undefined ? [] : [value];
		if (list.length === 0) return kind === 'text' ? 'Enter a value.' : 'Choose at least one value.';
		for (const item of list) {
			const problem = operandProblem(kind === 'multichoice' ? 'choice' : kind, item);
			if (problem) return problem;
		}
		return null;
	}
	if (Array.isArray(value)) return 'Enter a single value.';
	return operandProblem(kind, value);
}

const EMPTY_WORDS = 'Enter some words to look for.';

/** Why a row cannot be sent yet, or null when it is ready. Never throws. */
export function conditionProblem(c: Condition, catalogue: Catalogue): string | null {
	try {
		switch (c.kind) {
			case 'text': {
				const q = typeof c.q === 'string' ? c.q.trim() : '';
				if (!q) return EMPTY_WORDS;
				return [...q].length > MAX_TEXT_LENGTH ? 'Use 200 characters or fewer.' : null;
			}
			case 'description':
			case 'name': {
				if (!operatorTakesValue(c.op)) return null;
				const words = typeof c.value === 'string' ? c.value.trim() : '';
				if (!words) return c.kind === 'name' && c.op === '=' ? 'Enter a name.' : EMPTY_WORDS;
				return [...words].length > MAX_TEXT_LENGTH ? 'Use 200 characters or fewer.' : null;
			}
			case 'media':
			case 'source_picture':
			case 'source_link':
			case 'required':
				return null;
			case 'connection':
				return c.mode === 'to' && !c.item ? 'Choose an item.' : null;
			case 'collection': {
				if (c.in === undefined) return null;
				const count = Array.isArray(c.in) ? c.in.length : 0;
				if (count === 0) return 'Choose at least one collection.';
				return count > MAX_COLLECTION_IDS
					? `Choose ${MAX_COLLECTION_IDS} collections or fewer.`
					: null;
			}
			case 'type':
				if (c.in === undefined) return null;
				return Array.isArray(c.in) && c.in.length > 0 ? null : 'Choose at least one type.';
			case 'tag':
				return Array.isArray(c.tags) && c.tags.length > 0 ? null : 'Add at least one tag.';
			case 'favourite':
				return typeof c.value === 'boolean' ? null : 'Choose yes or no.';
			case 'date':
				return valueProblem('date', c.op, c.value);
			case 'field': {
				if (isBlank(c)) return 'Choose what to filter on.';
				const field = fieldOf(c, catalogue);
				// A field that no longer exists is left for the server to report.
				if (!field) return null;
				if (!operatorsForKind(field.kind).includes(c.op)) return 'Choose how to compare.';
				return valueProblem(field.kind, c.op, c.value);
			}
			default:
				return 'Choose what to filter on.';
		}
	} catch {
		return 'Choose what to filter on.';
	}
}

export type AppliedDraft = {
	query: Query;
	/** Draft path key to the same row's path key in `query`. */
	toApplied: Map<string, string>;
};

/** A connection without the rows about its own fields that are still being filled in. */
function finishedDetails(
	c: Condition,
	relationships: readonly RelationshipChoice[] | null
): Condition {
	if (c.kind !== 'connection' || !c.details) return c;
	const type = relationships?.find((r) => r.slug === c.relationship);
	const fields = type ? detailCatalogue(type) : buildCatalogue([]);
	const kept = c.details.children.filter(
		(child) => isGroup(child) || conditionProblem(child, fields) === null
	);
	return withDetails(c, kept);
}

/** The draft without unfinished rows, and where each kept row ended up. */
export function applyDraft(
	draft: Query,
	catalogue: Catalogue,
	relationships: readonly RelationshipChoice[] | null = null
): AppliedDraft {
	const toApplied = new Map<string, string>();
	const keep = (c: Condition, from: Path, to: Path): Condition => {
		if (c.kind !== 'connection') return c;
		if (c.details) c = finishedDetails(c, relationships);
		if (c.kind !== 'connection' || !c.where) return c;
		// Unfinished rows of the far-end filter go too; the connection itself stays.
		const where = walk(c.where, [...from, FAR_END], [...to, FAR_END]);
		if (where) return { ...c, where };
		const { where: _gone, ...bare } = c;
		return bare;
	};
	const walk = (group: Group, from: Path, to: Path): Group | null => {
		const children: Node[] = [];
		group.children.forEach((child, i) => {
			const path = [...from, i];
			const target = [...to, children.length];
			if (isGroup(child)) {
				const kept = walk(child, path, target);
				if (kept) {
					toApplied.set(pathKey(path), pathKey(target));
					children.push(kept);
				}
			} else if (conditionProblem(child, catalogue) === null) {
				toApplied.set(pathKey(path), pathKey(target));
				children.push(keep(child, path, target));
			}
		});
		if (children.length === 0) return null;
		if (group.op === 'not' && children.length !== 1) return null;
		return { op: group.op, children };
	};
	const where = draft.where ? walk(draft.where, [], []) : null;
	// A distance sort waits for the position it measures from.
	const sort = draft.sort.filter((key) => key.by !== 'distance' || isPoint(key));
	return { query: { ...draft, where, sort }, toApplied };
}

/** Invert `toApplied`: an applied path key to its draft path. */
export function draftPathFor(toApplied: Map<string, string>, appliedKey: string): Path | null {
	for (const [draftKey, key] of toApplied)
		if (key === appliedKey) return draftKey === '' ? [] : draftKey.split('.').map(Number);
	return null;
}

/** 1-based condition numbers in reading order, keyed by path. */
export function conditionNumbers(query: Query): Map<string, number> {
	const numbers = new Map<string, number>();
	const walk = (group: Group, path: Path) =>
		group.children.forEach((child, i) => {
			const at = [...path, i];
			if (isGroup(child)) walk(child, at);
			else {
				numbers.set(pathKey(at), numbers.size + 1);
				if (child.kind === 'connection' && child.where) walk(child.where, [...at, FAR_END]);
			}
		});
	if (query.where) walk(query.where, []);
	return numbers;
}

export function firstConditionPath(node: Node, path: Path): Path {
	if (!isGroup(node) || node.children.length === 0) return path;
	return firstConditionPath(node.children[0], [...path, 0]);
}

export type Chip = {
	key: string;
	path: Path;
	/** Path of the row to show when the chip is opened. */
	focus: Path;
	text: string;
	warning: boolean;
	/** What to say about the warning; null when the chip has none. */
	message: string | null;
};

const GROUP_WORDS = { and: 'All of', or: 'Any of', not: 'Not' } as const;

/** The conditions under `node`; `deep` also reads each connection's far-end filter. */
function conditionsIn(
	node: Node,
	path: Path,
	deep = false
): { condition: Condition; path: Path }[] {
	if (isGroup(node))
		return node.children.flatMap((child, i) => conditionsIn(child, [...path, i], deep));
	const own = { condition: node, path };
	if (!deep || node.kind !== 'connection' || !node.where) return [own];
	return [own, ...conditionsIn(node.where, [...path, FAR_END], deep)];
}

/** One chip per top-level row of the filter; a nested group becomes one chip. */
export function chipModels(
	query: Query,
	lookup: SummaryLookup,
	warned: ReadonlySet<string> = new Set(),
	messages: ReadonlyMap<string, string> = new Map()
): { lead: string | null; chips: Chip[] } {
	const root = query.where;
	if (!root) return { lead: null, chips: [] };
	const chips = root.children.map((child, i): Chip => {
		const path = [i];
		const inside = conditionsIn(child, path);
		const flagged = conditionsIn(child, path, true).find((c) => warned.has(pathKey(c.path)));
		const warning = flagged !== undefined;
		const texts = inside.map((c) => describeCondition(c.condition, lookup));
		const text = isGroup(child)
			? `${GROUP_WORDS[child.op] ?? 'Any of'}: ${texts.join('; ')}`
			: texts[0];
		return {
			key: pathKey(path),
			path,
			focus: firstConditionPath(child, path),
			text,
			warning,
			message: flagged
				? saysWhy(flagged.condition)
					? (messages.get(pathKey(flagged.path)) ?? missingFieldMessage(flagged.condition))
					: missingFieldMessage(flagged.condition)
				: null
		};
	});
	const lead =
		root.op === 'or' && chips.length > 1
			? 'Any of these:'
			: root.op === 'not'
				? 'None of these:'
				: null;
	return { lead, chips };
}

export type SortChoice = { value: string; label: string };

/** The sort choice for a field of a connection type, which items sort by at either end. */
export function connectionFieldSubject(type: string, key: string): string {
	return `connection:${JSON.stringify([type, key])}`;
}

export function parseConnectionFieldSubject(subject: string): { type: string; key: string } | null {
	if (!subject.startsWith('connection:')) return null;
	try {
		const parsed: unknown = JSON.parse(subject.slice('connection:'.length));
		if (!Array.isArray(parsed) || typeof parsed[0] !== 'string' || typeof parsed[1] !== 'string')
			return null;
		return { type: parsed[0], key: parsed[1] };
	} catch {
		return null;
	}
}

/** The sort choice for a field of the items at the other end of a connection type. */
export function linkedFieldSubject(relationship: string, type: string, key: string): string {
	return `linked:${JSON.stringify([relationship, type, key])}`;
}

export function parseLinkedFieldSubject(
	subject: string
): { relationship: string; type: string; key: string } | null {
	if (!subject.startsWith('linked:')) return null;
	try {
		const parsed: unknown = JSON.parse(subject.slice('linked:'.length));
		if (!Array.isArray(parsed) || !parsed.slice(0, 3).every((part) => typeof part === 'string'))
			return null;
		const [relationship, type, key] = parsed as string[];
		return parsed.length === 3 ? { relationship, type, key } : null;
	} catch {
		return null;
	}
}

export function sortValue(sort: SortKey[]): string {
	const first = sort[0];
	if (!first) return 'default';
	if (first.by === 'field' || first.by === 'distance')
		return fieldSubject(first.type ?? '', first.key ?? '');
	if (first.by === 'connection_field')
		return connectionFieldSubject(first.type ?? '', first.key ?? '');
	if (first.by === 'linked_field')
		return linkedFieldSubject(first.relationship ?? '', first.type ?? '', first.key ?? '');
	return first.by;
}

/**
 * The sort for a choice. `from` is given for a location field, which sorts by distance from
 * that position; the position may still be missing.
 */
export function sortFromValue(
	value: string,
	dir: 'asc' | 'desc',
	from?: { lat?: number; lon?: number }
): SortKey[] {
	if (value === 'name' || value === 'created' || value === 'updated' || value === 'edited')
		return [{ by: value, dir }];
	const connection = parseConnectionFieldSubject(value);
	if (connection) return [{ by: 'connection_field', ...connection, dir }];
	const linked = parseLinkedFieldSubject(value);
	if (linked) return [{ by: 'linked_field', ...linked, dir }];
	const field = parseFieldSubject(value);
	if (!field) return [];
	const key = { type: field.type, key: field.key, dir };
	if (!from) return [{ by: 'field', ...key }];
	return [{ by: 'distance', ...key, ...from }];
}

export function isDateCondition(c: Condition): c is DateCondition {
	return c.kind === 'date';
}

/** What the builder's rows and groups need from the panel. */
export type BuilderView = {
	/**
	 * What the conditions are about: items, a connection's own text, type and fields, or linked
	 * items (an item's own conditions, none about its connections).
	 */
	scope?: 'items' | 'connections' | 'linked';
	catalogue: Catalogue;
	/** Condition numbers by draft path key. */
	numbers: Map<string, number>;
	/** Draft path keys of rows the server could not match. */
	warned: ReadonlySet<string>;
	/** Draft path key of the row a server error names, and its message. */
	error: { key: string; message: string } | null;
	/** Every collection the person has (null while loading or if it could not be read). */
	collections: readonly { id: string; name: string }[] | null;
	/** The collection being edited; it cannot be picked (it cannot refer to itself). */
	excludeCollectionId: string | null;
	/** Reading the collections failed; `retryCollections` reads them again. */
	collectionsFailed: boolean;
	retryCollections(): void;
	/** The server's words for a flagged row, by draft path key. */
	warningMessages: ReadonlyMap<string, string>;
	/** Every relationship type (null while loading or if it could not be read). */
	relationships: readonly RelationshipChoice[] | null;
	/** Reading the relationships failed; `retryRelationships` reads them again. */
	relationshipsFailed: boolean;
	retryRelationships(): void;
	/** Items matching what was typed, for "Is connected to". */
	searchItems(text: string): Promise<ItemChoice[] | null>;
	/** An item's name: null when it is gone, undefined until known. */
	itemName(id: string): string | null | undefined;
	/** Note a picked item's name so the row can show it. */
	rememberItem(item: ItemChoice): void;
	/** Whether a connection row may sit at `path` (not inside another connection's filter). */
	canNestConnection(path: Path): boolean;
	canAddCondition: boolean;
	canAddGroup(groupPath: Path): boolean;
	update(path: Path, condition: Condition, options?: { debounce?: boolean }): void;
	remove(path: Path): void;
	addCondition(groupPath: Path): void;
	addGroup(groupPath: Path): void;
	setGroupOp(path: Path, op: 'and' | 'or'): void;
};

const PICKED_KINDS = new Set(['choice', 'multichoice', 'rating', 'date', 'boolean']);

/** Typed values wait for a pause before reaching the URL; picked ones apply at once. */
export function isTypedKind(kind: string): boolean {
	return !PICKED_KINDS.has(kind);
}

/** The options a choice or multiple-choice field offers (a linked list's are filled in on read). */
export function fieldOptions(field: FieldInfo | undefined): string[] {
	const prop: unknown = field?.prop;
	if (!isRec(prop)) return [];
	const items = isRec(prop.items) ? prop.items.enum : undefined;
	const list = Array.isArray(prop.enum) ? prop.enum : Array.isArray(items) ? items : [];
	return list.filter((o): o is string => typeof o === 'string');
}

/** Strings in a stored list value; anything else is dropped for display. */
export function stringList(value: unknown): string[] {
	const list = Array.isArray(value) ? value : value === undefined ? [] : [value];
	return list.filter((v): v is string => typeof v === 'string');
}

export const STALE_FIELD_MESSAGE = 'This field no longer exists, so nothing matches.';
export const STALE_COLLECTION_MESSAGE =
	'A collection here no longer exists, so it matches nothing.';
export const STALE_CONNECTION_MESSAGE =
	'A connection type or item here no longer exists, so it matches nothing.';
export const NO_ITEM_FIELD_MESSAGE = 'No item has this field.';
/** The same wording, lower-cased for the field picker's trigger. */
export const NO_ITEM_FIELD_NOTE = 'no item has this field';
export const GONE_SAVED_FIELD_MESSAGE = 'This saved field was removed.';
export const GONE_SAVED_FIELD_NOTE = 'removed';

/** Whether the server's own words say why, there being more than one thing that can be gone. */
export const saysWhy = (c: Condition): boolean =>
	c.kind === 'connection' || (c.kind === 'field' && c.op === 'in_area');

/** What to say about a field row that cannot be matched. */
export function missingFieldMessage(c: Condition): string {
	if (c.kind === 'collection') return STALE_COLLECTION_MESSAGE;
	if (c.kind === 'connection') return STALE_CONNECTION_MESSAGE;
	if (c.kind === 'field' && c.origin !== undefined) return GONE_SAVED_FIELD_MESSAGE;
	return c.kind === 'field' && c.field_kind !== undefined
		? NO_ITEM_FIELD_MESSAGE
		: STALE_FIELD_MESSAGE;
}

/** The group at `path`, or null when the path does not lead to one. */
export function groupAt(query: Query, path: Path): Group | null {
	let node: Node | undefined = query.where ?? undefined;
	for (const index of path) {
		if (!node) return null;
		if (isGroup(node)) node = node.children[index];
		else node = node.kind === 'connection' && index === FAR_END ? node.where : undefined;
	}
	return node && isGroup(node) ? node : null;
}

/** A stable key for comparing queries, whatever order their members were written in. */
export function queryKey(query: Query): string {
	return JSON.stringify(decodeQuery(encodeQuery(query)) ?? query);
}
export const STALE_SORT_MESSAGE = 'This field no longer exists, so it is not used for sorting.';

/** The server's reason for refusing a filter, and the filter path it names (if any). */
export type BuilderError = { message: string; path: Path | null };

const HIDDEN_BY_WIDGET = new Set(['number', 'rating', 'date', 'boolean', 'money']);

/**
 * A stored value the field's widget cannot display (text in a number field, say), so the row
 * can still show what is there. Null when the widget shows the value itself.
 */
export function strayValueText(kind: string, value: unknown): string | null {
	if (!HIDDEN_BY_WIDGET.has(kind) || value === undefined || value === '') return null;
	if (typeof value === 'string') return kind === 'date' && ISO_DATE.test(value) ? null : value;
	if (typeof value === 'number' || typeof value === 'boolean')
		return operandProblem(kind, value) ? String(value) : null;
	return null;
}

export const ARCHIVED_FIELD_MESSAGE = 'This field is archived, so nothing matches.';

export type FieldStatus = 'ok' | 'loading' | 'missing' | 'archived';

/**
 * Whether a field row's field can be offered: still loading the item types, gone, archived,
 * or fine. Rows about anything other than a field are always fine.
 */
export function fieldStatus(c: Condition, catalogue: Catalogue): FieldStatus {
	if (c.kind !== 'field' || isBlank(c)) return 'ok';
	if (!catalogue.loaded) return 'loading';
	if (c.origin !== undefined) {
		const listed =
			catalogue.savedFields === null ||
			catalogue.savedFields.length >= SAVED_FIELDS_CAP ||
			findSavedField(catalogue, c.origin, c.sub_key);
		return listed ? 'ok' : 'missing';
	}
	if (c.field_kind !== undefined) {
		// An unread listing, or one cut off at the server's cap, says nothing either way.
		const listed =
			catalogue.itemFields === null ||
			catalogue.itemFields.length >= ITEM_FIELDS_CAP ||
			findItemField(catalogue, c.field_kind, c.key ?? '');
		return listed ? 'ok' : 'missing';
	}
	const field = fieldOf(c, catalogue);
	if (!field) return 'missing';
	return field.archived ? 'archived' : 'ok';
}

/** The "Saved fields" options for the field picker, columns included. */
export function savedFieldPickerItems(catalogue: Catalogue): ComboboxItem[] {
	return savedFieldInfos(catalogue).map((f) => ({
		value: savedFieldSubject(f.origin ?? '', f.subKey),
		label: f.label,
		group: SAVED_FIELDS_LABEL,
		selectedLabel: `${SAVED_FIELDS_LABEL} › ${f.label}`
	}));
}

/** The "Any item type" options for the field picker; searchable by group name and label. */
export function itemFieldPickerItems(catalogue: Catalogue): ComboboxItem[] {
	const group = itemFieldGroup(catalogue);
	if (!group) return [];
	return group.options.map((o) => ({
		value: o.value,
		label: o.label,
		group: group.label,
		selectedLabel: `${group.label} › ${o.label}`
	}));
}

/** Path keys of rows on any item type or a saved field that reach nothing; the server does not flag these. */
export function missingItemFieldPaths(query: Query, catalogue: Catalogue): Set<string> {
	const out = new Set<string>();
	if (!query.where) return out;
	for (const { condition, path } of conditionsIn(query.where, [], true)) {
		if (
			condition.kind === 'field' &&
			(condition.field_kind !== undefined || condition.origin !== undefined) &&
			fieldStatus(condition, catalogue) === 'missing'
		)
			out.add(pathKey(path));
	}
	return out;
}

export const DELETED_COLLECTION_LABEL = 'Deleted collection';

/** The name of a collection a row names, or a stand-in when it is gone or still loading. */
export function collectionLabel(
	collections: readonly { id: string; name: string }[] | null,
	id: string
): string {
	if (collections === null) return 'Collection';
	return collections.find((c) => c.id === id)?.name ?? DELETED_COLLECTION_LABEL;
}

/** The relationship slugs and linked item ids a query names, for the caller to resolve. */
export function connectionReferences(query: Query): {
	relationships: string[];
	items: string[];
	any: boolean;
} {
	const relationships = new Set<string>();
	const items = new Set<string>();
	let any = false;
	const walk = (group: Group) => {
		for (const child of group.children) {
			if (isGroup(child)) walk(child);
			else if (child.kind === 'connection') {
				any = true;
				if (child.relationship) relationships.add(child.relationship);
				if (child.item) items.add(child.item);
				if (child.where) walk(child.where);
			}
		}
	};
	if (query.where) walk(query.where);
	return { relationships: [...relationships], items: [...items], any };
}
