import contract from '$shared/contracts/expression-functions.json';

/**
 * The formula builder's model of a computed field's expression (the backend's
 * `domain/expression.py`). The functions and the kinds of field an expression can read come from
 * `shared/contracts/expression-functions.json`, which the backend checks against its registry.
 * A `Draft` may have empty places while it is being built; `toExpression` gives the finished tree.
 */

export type ValueType = 'number' | 'text' | 'date' | 'partialdate' | 'boolean' | 'money';
export type LiteralValue = string | number | boolean;

export type Direction = 'out' | 'in' | 'any';
export type RelatedFn = 'count' | 'sum' | 'avg' | 'min' | 'max';

/**
 * A value worked out from the items connected to this one: how many, or a total, average, lowest
 * or highest of a field of them (or of the connections themselves). `key` and `result` are only
 * for the ones that read a field. `where` is a filter on the items the builder does not edit yet;
 * it is kept as it was read, so changing a formula does not lose it.
 */
export type Related = {
	fn: RelatedFn;
	relationship: string;
	direction: Direction;
	on?: 'item' | 'connection';
	key?: string;
	result?: ValueType;
	where?: Record<string, unknown>;
};

export type Draft =
	| { op: 'literal'; type: ValueType; value: LiteralValue }
	| { op: 'field'; key: string }
	| { op: 'call'; fn: string; args: Draft[] }
	| ({ op: 'related' } & Related)
	| null;
type Node = NonNullable<Draft>;

/** The tree as the server stores it. */
export type Expression = { v: 1; expr: unknown };

export type ExpressionFunction = {
	name: string;
	label: string;
	group: string;
	params: { label: string; type: ValueType }[];
	result: ValueType;
	phrase: string;
};

/** A field an expression can read, as the formula builder lists it. */
export type FieldOption = { key: string; label: string; type: ValueType };

/** A connection type a formula can count, as the formula builder lists it. */
export type RelationshipOption = { slug: string; label: string; directional: boolean };

/**
 * What a formula can read off the items connected to this one sits in the calculation list
 * beside the functions, though they are not functions: each takes a connection type and a
 * direction, and all but the count a field to read.
 */
export const CONNECTED: (ExpressionFunction & { related: RelatedFn })[] = [
	['count', 'Number of connected items'],
	['sum', 'Total of a field of connected items'],
	['avg', 'Average of a field of connected items'],
	['min', 'Lowest of a field of connected items'],
	['max', 'Highest of a field of connected items']
].map(([fn, label]) => ({
	name: `related.${fn}`,
	label,
	group: 'Connections',
	params: [],
	result: 'number' as const,
	phrase: '',
	related: fn as RelatedFn
}));

/** The calculations that read connected items and give a value that fits `expected`. */
export function connectedGiving(expected: ValueType | null) {
	return CONNECTED.filter(
		(c) =>
			expected === null ||
			fits(expected, 'number') ||
			(['min', 'max'].includes(c.related) && fits(expected, 'date'))
	);
}

/** The types of field a calculation over connected items can read. */
export function readableTypes(fn: RelatedFn): ValueType[] {
	return fn === 'count' ? [] : fn === 'min' || fn === 'max' ? ['number', 'date'] : ['number'];
}

const RELATED_WORDS: Record<RelatedFn, string> = {
	count: 'number',
	sum: 'total',
	avg: 'average',
	min: 'lowest',
	max: 'highest'
};

/** A field of the items at the far end of a connection, or of the connection, that can be read. */
export type ReadableField = {
	key: string;
	label: string;
	on: 'item' | 'connection';
	type: ValueType;
};

/** How a direction reads next to a connection type's name. */
export const DIRECTION_WORDS: Record<Direction, string> = {
	out: 'going out from this item',
	in: 'coming in to this item',
	any: 'either way'
};

export const FUNCTIONS = contract.functions as ExpressionFunction[];
export const TYPE_WORDS = contract.types as Record<ValueType, string>;
const FIELD_KINDS = contract.field_kinds as Record<string, ValueType>;

// Kinds a collector can type a value for: an amount of money needs its currency, so it comes
// from a field.
const LITERAL_TYPES: ValueType[] = ['number', 'text', 'boolean', 'date', 'partialdate'];

export function functionNamed(name: string): ExpressionFunction | undefined {
	return FUNCTIONS.find((f) => f.name === name);
}

/** The type a field of `kind` gives an expression, or null if it cannot be used. */
export function typeOfKind(kind: string): ValueType | null {
	return FIELD_KINDS[kind] ?? null;
}

/** Whether a value of type `actual` may go where `expected` is asked (a date is a partial date). */
export function fits(expected: ValueType, actual: ValueType): boolean {
	return expected === actual || (expected === 'partialdate' && actual === 'date');
}

/** The functions whose result may go where `expected` is asked; all of them when it is null. */
export function functionsGiving(expected: ValueType | null): ExpressionFunction[] {
	return FUNCTIONS.filter((f) => expected === null || fits(expected, f.result));
}

export function canTypeValue(expected: ValueType): boolean {
	return LITERAL_TYPES.includes(expected);
}

/** A starting value for something typed in, or null where the person must give one. */
export function emptyLiteral(type: ValueType): Draft {
	if (!canTypeValue(type)) return null;
	const value: LiteralValue = type === 'number' ? 0 : type === 'boolean' ? false : '';
	return { op: 'literal', type, value };
}

/** The type a draft gives, or null while it is not worked out (an empty place, an unknown name). */
export function typeOf(draft: Draft, fields: FieldOption[]): ValueType | null {
	if (draft === null) return null;
	if (draft.op === 'literal') return draft.type;
	if (draft.op === 'field') return fields.find((f) => f.key === draft.key)?.type ?? null;
	if (draft.op === 'related') return draft.fn === 'count' ? 'number' : (draft.result ?? null);
	return functionNamed(draft.fn)?.result ?? null;
}

/** Whether every place is filled with something that fits, so the draft can be saved. */
export function isComplete(draft: Draft, fields: FieldOption[]): boolean {
	if (draft === null) return false;
	if (draft.op === 'literal') return literalFilled(draft);
	if (draft.op === 'field') return fields.some((f) => f.key === draft.key);
	if (draft.op === 'related') {
		return draft.relationship !== '' && (draft.fn === 'count' || (!!draft.key && !!draft.result));
	}
	const fn = functionNamed(draft.fn);
	if (!fn || draft.args.length !== fn.params.length) return false;
	return draft.args.every((arg, i) => {
		const given = typeOf(arg, fields);
		return given !== null && fits(fn.params[i].type, given) && isComplete(arg, fields);
	});
}

function literalFilled(draft: Extract<Node, { op: 'literal' }>): boolean {
	if (draft.type === 'number')
		return typeof draft.value === 'number' && Number.isFinite(draft.value);
	if (draft.type === 'boolean') return typeof draft.value === 'boolean';
	if (typeof draft.value !== 'string') return false;
	if (draft.type === 'text') return true;
	if (draft.type === 'date') return /^\d{4}-\d{2}-\d{2}$/.test(draft.value);
	return /^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?$/.test(draft.value);
}

/** A sentence for what the draft works out, such as "the age in years from Born". */
export function describe(
	draft: Draft,
	fields: FieldOption[],
	relationships: RelationshipOption[] = [],
	readable: ReadableField[] = []
): string {
	if (draft === null) return '…';
	if (draft.op === 'field') return fields.find((f) => f.key === draft.key)?.label ?? '…';
	if (draft.op === 'related') {
		const name = relationships.find((r) => r.slug === draft.relationship)?.label ?? '…';
		const narrowed = draft.where && (draft.on ?? 'item') === 'item' ? ', only some of them' : '';
		const where = `${name} connections of this item, ${DIRECTION_WORDS[draft.direction]}${narrowed}`;
		if (draft.fn === 'count') return `the number of ${where}`;
		const field =
			readable.find((f) => f.key === draft.key && f.on === (draft.on ?? 'item'))?.label ??
			draft.key ??
			'…';
		const side = draft.on === 'connection' ? 'the connections' : 'the items at the other end';
		return `the ${RELATED_WORDS[draft.fn]} of ${field} on ${side} of ${where}`;
	}
	if (draft.op === 'literal') {
		return draft.type === 'text'
			? `“${String(draft.value)}”`
			: draft.type === 'boolean'
				? draft.value
					? 'yes'
					: 'no'
				: String(draft.value || '…');
	}
	const fn = functionNamed(draft.fn);
	if (!fn) return '…';
	return fn.phrase.replace(/\{(\d+)\}/g, (_, i: string) =>
		describe(draft.args[Number(i)] ?? null, fields, relationships, readable)
	);
}

/** The tree for a finished draft, or null while it is incomplete. */
export function toExpression(draft: Draft, fields: FieldOption[]): Expression | null {
	return isComplete(draft, fields) ? { v: 1, expr: toNode(draft as Node) } : null;
}

function toNode(node: Node): unknown {
	if (node.op === 'literal') return { op: 'literal', type: node.type, value: node.value };
	if (node.op === 'field') return { op: 'field', key: node.key };
	if (node.op === 'related') {
		return {
			op: 'related',
			fn: node.fn,
			relationship: node.relationship,
			direction: node.direction,
			...(node.fn === 'count' ? {} : { on: node.on ?? 'item', key: node.key, result: node.result }),
			...(node.where ? { where: node.where } : {})
		};
	}
	return { op: 'call', fn: node.fn, args: node.args.map((a) => toNode(a as Node)) };
}

/** Read a stored tree into a draft; anything unrecognised becomes an empty place. */
export function fromExpression(raw: unknown): Draft {
	const body = raw as { v?: unknown; expr?: unknown } | null;
	return body && typeof body === 'object' && body.v === 1 ? fromNode(body.expr) : null;
}

const RELATED_FNS: RelatedFn[] = ['count', 'sum', 'avg', 'min', 'max'];

function relatedFromNode(node: Record<string, unknown>): Draft {
	const { fn, relationship, direction, on, key, result } = node;
	const where =
		node.where && typeof node.where === 'object' && !Array.isArray(node.where)
			? { where: node.where as Record<string, unknown> }
			: {};
	if (!RELATED_FNS.includes(fn as RelatedFn) || typeof relationship !== 'string') return null;
	if (direction !== 'out' && direction !== 'in' && direction !== 'any') return null;
	if (fn === 'count') return { op: 'related', fn: 'count', relationship, direction, ...where };
	if (typeof key !== 'string' || typeof result !== 'string' || !(result in TYPE_WORDS)) return null;
	return {
		op: 'related',
		fn: fn as RelatedFn,
		relationship,
		direction,
		on: on === 'connection' ? 'connection' : 'item',
		key,
		result: result as ValueType,
		...where
	};
}

function fromNode(raw: unknown): Draft {
	if (!raw || typeof raw !== 'object') return null;
	const node = raw as Record<string, unknown>;
	if (node.op === 'field' && typeof node.key === 'string') return { op: 'field', key: node.key };
	if (node.op === 'related') return relatedFromNode(node);
	if (node.op === 'call' && typeof node.fn === 'string') {
		const args = Array.isArray(node.args) ? node.args : [];
		return { op: 'call', fn: node.fn, args: args.map(fromNode) };
	}
	if (
		node.op === 'literal' &&
		typeof node.type === 'string' &&
		node.type in TYPE_WORDS &&
		(typeof node.value === 'string' ||
			typeof node.value === 'number' ||
			typeof node.value === 'boolean')
	) {
		return { op: 'literal', type: node.type as ValueType, value: node.value };
	}
	return null;
}

/** A call of `fn` with every place empty. */
export function emptyCall(fn: ExpressionFunction): Draft {
	return { op: 'call', fn: fn.name, args: fn.params.map(() => null) };
}

/**
 * Change the function of a call, keeping the arguments that still fit their new place and
 * emptying the rest, so switching "Add" to "Multiply" keeps both numbers.
 */
export function withFunction(
	draft: Extract<Node, { op: 'call' }>,
	fn: ExpressionFunction,
	fields: FieldOption[]
): Draft {
	return {
		op: 'call',
		fn: fn.name,
		args: fn.params.map((param, i) => {
			const old = draft.args[i] ?? null;
			const given = typeOf(old, fields);
			return given !== null && fits(param.type, given) ? old : null;
		})
	};
}

/** The fields of a type's editor that an expression can read, with the type each gives. */
export function fieldOptions(
	fields: readonly { key: string; label: string; kind: string; config?: Record<string, unknown> }[],
	except?: string
): FieldOption[] {
	const options: FieldOption[] = [];
	for (const f of fields) {
		if (f.key === except) continue;
		const type = f.kind === 'computed' ? resultOf(f.config?.draft as Draft) : typeOfKind(f.kind);
		if (type !== null) options.push({ key: f.key, label: f.label || f.key, type });
	}
	return options;
}

// A computed field gives the type its own formula gives.
function resultOf(draft: Draft): ValueType | null {
	if (draft !== null && draft.op === 'related') {
		return draft.fn === 'count' ? 'number' : (draft.result ?? null);
	}
	return draft !== null && draft.op === 'call' ? (functionNamed(draft.fn)?.result ?? null) : null;
}

/** A draft with each field it reads renamed through `renamed` (old key to new key). */
export function renameFields(draft: Draft, renamed: ReadonlyMap<string, string>): Draft {
	if (draft === null || draft.op === 'literal' || draft.op === 'related') return draft;
	if (draft.op === 'field') return { op: 'field', key: renamed.get(draft.key) ?? draft.key };
	return { ...draft, args: draft.args.map((arg) => renameFields(arg, renamed)) };
}

/**
 * A field with the fields it reads renamed: a computed field's formula, and the two figures of a
 * progress field. A new field's key is only settled when the schema is saved, so they are written
 * with the keys the fields end up with.
 */
export function renameFormulaFields<T extends { kind: string; config?: Record<string, unknown> }>(
	field: T,
	renamed: ReadonlyMap<string, string>
): T {
	if (renamed.size === 0 || !field.config) return field;
	if (field.kind === 'progress') {
		const config = { ...field.config };
		for (const part of ['done', 'total']) {
			const key = config[part];
			if (typeof key === 'string' && renamed.has(key)) config[part] = renamed.get(key);
		}
		return { ...field, config };
	}
	if (field.kind !== 'computed') return field;
	const draft = renameFields((field.config.draft ?? null) as Draft, renamed);
	const expression = field.config.expression
		? toExpressionUnchecked(draft)
		: (field.config.expression ?? null);
	return { ...field, config: { ...field.config, draft, expression } };
}

// The tree of a draft that was already checked complete: its parts are renamed, not changed.
function toExpressionUnchecked(draft: Draft): Expression | null {
	return draft === null ? null : { v: 1, expr: toNode(draft) };
}
