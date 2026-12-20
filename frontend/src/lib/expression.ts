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

export type Draft =
	| { op: 'literal'; type: ValueType; value: LiteralValue }
	| { op: 'field'; key: string }
	| { op: 'call'; fn: string; args: Draft[] }
	| { op: 'related'; fn: 'count'; relationship: string; direction: Direction }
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
 * Counting the items connected to this one sits in the calculation list beside the functions,
 * though it is not one: it takes no places, only a connection type and a direction.
 */
export const CONNECTED_COUNT: ExpressionFunction = {
	name: 'related.count',
	label: 'Number of connected items',
	group: 'Connections',
	params: [],
	result: 'number',
	phrase: ''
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
	if (draft.op === 'related') return 'number';
	return functionNamed(draft.fn)?.result ?? null;
}

/** Whether every place is filled with something that fits, so the draft can be saved. */
export function isComplete(draft: Draft, fields: FieldOption[]): boolean {
	if (draft === null) return false;
	if (draft.op === 'literal') return literalFilled(draft);
	if (draft.op === 'field') return fields.some((f) => f.key === draft.key);
	if (draft.op === 'related') return draft.relationship !== '';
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
	relationships: RelationshipOption[] = []
): string {
	if (draft === null) return '…';
	if (draft.op === 'field') return fields.find((f) => f.key === draft.key)?.label ?? '…';
	if (draft.op === 'related') {
		const name = relationships.find((r) => r.slug === draft.relationship)?.label ?? '…';
		return `the number of ${name} connections of this item, ${DIRECTION_WORDS[draft.direction]}`;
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
		describe(draft.args[Number(i)] ?? null, fields, relationships)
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
			direction: node.direction
		};
	}
	return { op: 'call', fn: node.fn, args: node.args.map((a) => toNode(a as Node)) };
}

/** Read a stored tree into a draft; anything unrecognised becomes an empty place. */
export function fromExpression(raw: unknown): Draft {
	const body = raw as { v?: unknown; expr?: unknown } | null;
	return body && typeof body === 'object' && body.v === 1 ? fromNode(body.expr) : null;
}

function fromNode(raw: unknown): Draft {
	if (!raw || typeof raw !== 'object') return null;
	const node = raw as Record<string, unknown>;
	if (node.op === 'field' && typeof node.key === 'string') return { op: 'field', key: node.key };
	if (
		node.op === 'related' &&
		node.fn === 'count' &&
		typeof node.relationship === 'string' &&
		(node.direction === 'out' || node.direction === 'in' || node.direction === 'any')
	) {
		return {
			op: 'related',
			fn: 'count',
			relationship: node.relationship,
			direction: node.direction
		};
	}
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
	if (draft !== null && draft.op === 'related') return 'number';
	return draft !== null && draft.op === 'call' ? (functionNamed(draft.fn)?.result ?? null) : null;
}

/** A draft with each field it reads renamed through `renamed` (old key to new key). */
export function renameFields(draft: Draft, renamed: ReadonlyMap<string, string>): Draft {
	if (draft === null || draft.op === 'literal' || draft.op === 'related') return draft;
	if (draft.op === 'field') return { op: 'field', key: renamed.get(draft.key) ?? draft.key };
	return { ...draft, args: draft.args.map((arg) => renameFields(arg, renamed)) };
}

/**
 * A computed field with the fields its formula reads renamed. A new field's key is only settled
 * when the schema is saved, so the formula is written with the keys they end up with.
 */
export function renameFormulaFields<T extends { kind: string; config?: Record<string, unknown> }>(
	field: T,
	renamed: ReadonlyMap<string, string>
): T {
	if (field.kind !== 'computed' || renamed.size === 0 || !field.config) return field;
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
