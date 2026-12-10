import { coreForProp } from '$lib/field-types';
import { readPropMeta } from '$lib/prop-meta';
import type { AttributesSchema, JsonSchemaProperty } from '$lib/schema-types';

type Node = Record<string, unknown>;

function isNode(value: unknown): value is Node {
	return typeof value === 'object' && value !== null;
}

function decode(segment: string): string {
	let text = segment;
	try {
		text = decodeURIComponent(segment);
	} catch {
		// keep the raw segment
	}
	return text.replace(/~1/g, '/').replace(/~0/g, '~');
}

/**
 * The wording for a failed keyword on `prop`. A part of a compound value (a location's
 * latitude) has no kind of its own, so the field that owns it is asked first.
 */
function worded(
	prop: JsonSchemaProperty | undefined,
	owner: JsonSchemaProperty | undefined,
	keyword: string,
	value: unknown
): string | null {
	if (!prop) return null;
	const owned = owner && !readPropMeta(prop).kind;
	return (
		(owned ? coreForProp(owner)?.formatError?.(keyword, value) : null) ??
		coreForProp(prop)?.formatError?.(keyword, value) ??
		null
	);
}

/** The nearest typed property above a validator's keyword location, and the keyword's value. */
function locate(
	schema: AttributesSchema,
	keywordLocation: string
): {
	prop: JsonSchemaProperty | undefined;
	owner: JsonSchemaProperty | undefined;
	value: unknown;
} {
	let current: unknown = schema;
	let prop: JsonSchemaProperty | undefined;
	let owner: JsonSchemaProperty | undefined;
	for (const raw of keywordLocation.replace(/^#\/?/, '').split('/')) {
		if (!isNode(current) && !Array.isArray(current)) break;
		current = (current as Node)[decode(raw)];
		if (isNode(current) && !Array.isArray(current) && 'type' in current) {
			if (prop) owner = prop;
			prop = current as unknown as JsonSchemaProperty;
		}
	}
	return { prop, owner, value: current };
}

/** Friendly message for a client-side validator error. */
export function friendlyClientError(
	schema: AttributesSchema,
	error: { keyword: string; keywordLocation: string; error: string }
): string {
	const { prop, owner, value } = locate(schema, error.keywordLocation);
	return worded(prop, owner, error.keyword, value) || error.error || 'Invalid value';
}

// These only say that something inside them failed; the error for that follows.
const WRAPPERS = new Set(['properties', 'items']);

/** The first client-side message for each top-level field. */
export function clientErrorsToFields(
	schema: AttributesSchema,
	errors: { keyword: string; keywordLocation: string; instanceLocation: string; error: string }[]
): Record<string, string> {
	const out: Record<string, string> = {};
	for (const error of errors) {
		const key = topLevelKey(error.instanceLocation);
		if (!key || key in out || WRAPPERS.has(error.keyword)) continue;
		out[key] = friendlyClientError(schema, error);
	}
	return out;
}

/** Property at a JSON Pointer such as `/cover_file` or `/tracks/0/code`. */
function propAtPath(schema: AttributesSchema, path: string): JsonSchemaProperty | undefined {
	let current: Node = schema as unknown as Node;
	for (const raw of path.split('/').filter((s) => s !== '')) {
		const segment = decode(raw);
		const props = current.properties;
		if (isNode(props) && Object.hasOwn(props, segment)) current = props[segment] as Node;
		else if (/^\d+$/.test(segment) && isNode(current.items)) current = current.items as Node;
		else return undefined;
	}
	return current as unknown as JsonSchemaProperty;
}

/** Friendly message for a server validation error (`path`, `keyword`, `value`, `message`). */
export function friendlyServerError(
	schema: AttributesSchema | null,
	error: { path?: string; message?: string; keyword?: string; value?: unknown }
): string {
	const prop = schema && error.path ? propAtPath(schema, error.path) : undefined;
	const above = error.path?.slice(0, error.path.lastIndexOf('/'));
	const owner = schema && above ? propAtPath(schema, above) : undefined;
	const friendly = error.keyword ? worded(prop, owner, error.keyword, error.value) : null;
	return friendly || error.message || 'Invalid value';
}

/** The top-level attribute key of an instance location such as `#/tracks/0/code` or `/tracks`. */
export function topLevelKey(location: string): string {
	return decode(location.replace(/^#?\/?/, '').split('/')[0] ?? '');
}

/**
 * Map server validation errors onto top-level fields (an error inside a table row is shown on
 * the table). The first error per field wins.
 */
export function serverErrorsToFields(
	schema: AttributesSchema | null,
	errors: { path?: string; message?: string; keyword?: string; value?: unknown }[]
): Record<string, string> {
	const out: Record<string, string> = {};
	for (const e of errors) {
		if (!e.path || e.path === '/') continue;
		const key = topLevelKey(e.path);
		if (key && !(key in out)) out[key] = friendlyServerError(schema, e);
	}
	return out;
}
