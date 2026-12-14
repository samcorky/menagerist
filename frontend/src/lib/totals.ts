import type {
	NodeAggregateResponse,
	NodeMeasureRequest,
	NodeMeasureResponse,
	NodeMeasureValueResponse
} from '$lib/api/client';
import { readPropMeta } from '$lib/prop-meta';
import { formatFieldValue, type Catalogue, type FieldInfo } from '$lib/query/fields';
import type { Query } from '$lib/query/types';

/**
 * Totals shown above a collection's items: sums, averages and extremes of its fields, worked out
 * by `POST /nodes/aggregate`. This file is the pure part: which totals to show when the person
 * has not chosen (money summed, numbers averaged), the words for each, and how a result reads.
 */

export type TotalFunction = 'count' | 'missing' | 'sum' | 'avg' | 'min' | 'max';

/** The most totals a collection shows (the server accepts ten). */
export const MAX_TOTALS = 10;
/** What the automatic totals pick: money fields to add up, number fields to average. */
export const AUTO_MONEY = 3;
export const AUTO_NUMBERS = 2;

const ADDABLE: readonly TotalFunction[] = ['sum', 'avg', 'min', 'max'];
const FUNCTIONS_BY_KIND: Readonly<Record<string, readonly TotalFunction[]>> = {
	money: ADDABLE,
	number: ADDABLE,
	duration: ADDABLE,
	rating: ADDABLE,
	date: ['min', 'max'],
	partialdate: ['min', 'max'],
	location: ['count', 'missing']
};

/** The "field" that counts items: no field at all, so it is there with or without any types. */
export const ITEMS_KIND = 'items';

const DATE_KINDS = new Set(['date', 'partialdate']);

/** The functions a total of this kind of field can take; none when it cannot be totalled. */
export function functionsFor(kind: string): readonly TotalFunction[] {
	return kind === ITEMS_KIND ? ['count'] : (FUNCTIONS_BY_KIND[kind] ?? []);
}

/** "Total", "Average", "Lowest", "Highest"; "Earliest" and "Latest" for a date. */
export function functionLabel(fn: string, kind: string | null): string {
	const date = kind !== null && DATE_KINDS.has(kind);
	switch (fn) {
		case 'count':
			return 'With a place';
		case 'missing':
			return 'Without a place';
		case 'sum':
			return 'Total';
		case 'avg':
			return 'Average';
		case 'min':
			return date ? 'Earliest' : 'Lowest';
		case 'max':
			return date ? 'Latest' : 'Highest';
		default:
			return fn;
	}
}

/** What a total can be split by: the figure for each item type, or for each tag. */
export type Split = 'type' | 'tag';

/** Most groups a split lists; the rest are folded into "Other" (the server's `other` row). */
export const SPLIT_LIMIT = 5;

const SPLIT_LABELS: Record<Split, string> = { type: 'Item type', tag: 'Tag' };

export const isSplit = (value: unknown): value is Split => value === 'type' || value === 'tag';

export const splitLabel = (by: Split): string => SPLIT_LABELS[by];

/** A total: a function over one type's field or a saved field, perhaps split by type or tag. */
export type Total = NodeMeasureRequest & { by?: Split };

/** The same total, however its keys were written. */
export function totalKey(total: Total): string {
	return JSON.stringify([
		total.fn,
		total.type ?? null,
		total.key ?? null,
		total.origin ?? null,
		total.by ?? null
	]);
}

/** The measure to send the server: how a total is split is asked for apart from what it is. */
export function measureOf(total: Total): NodeMeasureRequest {
	const { by: _by, ...measure } = total;
	return measure;
}

/** Each split asked for, with the totals split that way; the order they were first chosen. */
export function splitsOf(totals: readonly Total[]): { by: Split; totals: Total[] }[] {
	const found = new Map<Split, Total[]>();
	for (const total of totals) {
		if (total.by) found.set(total.by, [...(found.get(total.by) ?? []), total]);
	}
	return [...found].map(([by, list]) => ({ by, totals: list }));
}

/** The condition tree of everything on a collection, manual or smart. */
export function collectionTotalsQuery(collectionId: string): Query {
	return {
		v: 1,
		where: {
			op: 'and',
			children: [{ kind: 'collection', mode: 'any', in: [collectionId] }]
		}
	} as Query;
}

/** The fields a type holds itself: not an archived one, a column, or one its parent also has. */
function ownFields(catalogue: Catalogue): FieldInfo[] {
	const parents = new Map(catalogue.types.map((t) => [t.slug, t.parent ?? null]));
	const keysOf = new Map<string, Set<string>>();
	for (const field of catalogue.fields) {
		if (field.subKey !== undefined || field.archived) continue;
		const keys = keysOf.get(field.type) ?? new Set<string>();
		keys.add(field.key);
		keysOf.set(field.type, keys);
	}
	return catalogue.fields.filter((field) => {
		if (field.subKey !== undefined || field.archived) return false;
		const parent = parents.get(field.type);
		return !(parent && keysOf.get(parent)?.has(field.key));
	});
}

function originOf(field: FieldInfo): string | null {
	const origin = readPropMeta(field.prop).origin;
	if (typeof origin !== 'object' || origin === null) return null;
	const preset = (origin as { preset?: unknown }).preset;
	return typeof preset === 'string' ? preset : null;
}

/** The measure that reads a field: its saved field when it has one, so every type is covered. */
function readField(field: FieldInfo, fn: TotalFunction): Total {
	const origin = originOf(field);
	return origin ? { fn, origin } : { fn, type: field.type, key: field.key };
}

/** The types the items are of, with the parent of each subtype, since its items hold those fields. */
function typesPresent(catalogue: Catalogue, typeSlugs: readonly string[]): Set<string> {
	const present = new Set(typeSlugs);
	for (const t of catalogue.types) {
		if (t.parent && present.has(t.slug)) present.add(t.parent);
	}
	return present;
}

/**
 * The totals to show when the person has not chosen: up to three money fields added up and two
 * number fields averaged, from the item types in the collection (a type counts when it or one
 * of its subtypes has items). An empty collection, or one with nothing to total, shows none.
 */
export function automaticTotals(catalogue: Catalogue, typeSlugs: readonly string[]): Total[] {
	const present = typesPresent(catalogue, typeSlugs);
	const picked: Total[] = [];
	const seen = new Set<string>();
	const take = (kind: string, fn: TotalFunction, limit: number) => {
		let taken = 0;
		for (const field of ownFields(catalogue)) {
			if (taken >= limit) return;
			if (field.kind !== kind || !present.has(field.type)) continue;
			const total = readField(field, fn);
			if (seen.has(totalKey(total))) continue;
			seen.add(totalKey(total));
			picked.push(total);
			taken += 1;
		}
	};
	take('money', 'sum', AUTO_MONEY);
	take('number', 'avg', AUTO_NUMBERS);
	return picked;
}

/** Each total once, in order: a repeat would share its row and its value with the first. */
export function uniqueTotals(totals: readonly Total[]): Total[] {
	const seen = new Set<string>();
	return totals.filter((total) => {
		const key = totalKey(total);
		if (seen.has(key)) return false;
		seen.add(key);
		return true;
	});
}

/** The totals to show: the person's own when they have chosen, otherwise the automatic ones. */
export function shownTotals(chosen: Total[] | null | undefined, automatic: Total[]): Total[] {
	return uniqueTotals(chosen ?? automatic);
}

export type TotalChoice = {
	/** `type/key`, or `origin:id`: what the field menu selects. */
	value: string;
	label: string;
	kind: string;
	field: Pick<Total, 'type' | 'key' | 'origin'>;
};

/**
 * The fields a total can be taken of, labelled "Price (Film)", for the Add a total menu. With
 * `typeSlugs` only the fields of the item types the items are of are offered (a collection of
 * books is not asked about film budgets), together with any field a `chosen` total already
 * reads, so one the person set up never loses its option. Without it, every field.
 */
export function totalChoices(
	catalogue: Catalogue,
	typeSlugs?: readonly string[],
	chosen: readonly Total[] = []
): TotalChoice[] {
	const present = typeSlugs === undefined ? null : typesPresent(catalogue, typeSlugs);
	const kept = new Set(chosen.map((total) => totalField(total, catalogue)).filter(Boolean));
	const choices: TotalChoice[] = [];
	for (const field of ownFields(catalogue)) {
		if (functionsFor(field.kind).length === 0) continue;
		if (present && !present.has(field.type) && !kept.has(field)) continue;
		choices.push({
			value: `${field.type}/${field.key}`,
			label: `${field.label} (${field.typeLabel})`,
			kind: field.kind,
			field: { type: field.type, key: field.key }
		});
	}
	choices.sort((a, b) => a.label.localeCompare(b.label, 'en-GB'));
	// Last, so the menu still opens on a field; the only choice when there are no fields yet.
	choices.push({ value: ITEMS_KIND, label: 'Number of items', kind: ITEMS_KIND, field: {} });
	return choices;
}

function fieldFor(catalogue: Catalogue, total: Total): FieldInfo | undefined {
	if (total.origin) return catalogue.fields.find((f) => originOf(f) === total.origin);
	return catalogue.fields.find(
		(f) => f.subKey === undefined && f.type === total.type && f.key === total.key
	);
}

/** "Total price", "Average rating", or "Items"; the key when the field has gone. */
export function describeTotal(total: Total, catalogue: Catalogue): string {
	if (total.fn === 'count' && !total.key && !total.origin) return 'Items';
	const field = fieldFor(catalogue, total);
	const name = (field?.label ?? total.key ?? 'field').toLowerCase();
	if (total.fn === 'count') return `Items with ${name}`;
	if (total.fn === 'missing') return `Items without ${name}`;
	return `${functionLabel(total.fn, field?.kind ?? null)} ${name}`;
}

/** One total's figure for each group, and for the groups the limit left out. */
export type Breakdown = {
	rows: { label: string; measure: NodeMeasureValueResponse }[];
	other: { groups: number; measure: NodeMeasureValueResponse } | null;
};

/** The groups of a split answer, read for the measure at `index` of the request. */
export function breakdownOf(response: NodeAggregateResponse, index: number): Breakdown | null {
	const groups = response.groups;
	if (!groups) return null;
	const rows = groups.flatMap((group) => {
		const measure = group.measures[index];
		return measure ? [{ label: group.label, measure }] : [];
	});
	const measure = response.other?.measures[index];
	return {
		rows,
		other: response.other && measure ? { groups: response.other.groups, measure } : null
	};
}

const NUMBER = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 });

/** An amount in its own currency ("£1,204.50"); the code after the number when it is unknown. */
export function formatMoney(value: number, currency: string): string {
	try {
		return new Intl.NumberFormat('en-GB', { style: 'currency', currency }).format(value);
	} catch {
		return `${NUMBER.format(value)} ${currency}`;
	}
}

/** One shown value of a total. */
export type ShownValue = { text: string; currency?: string };

/**
 * How a result reads: one entry per currency for money, never converted or added together; a
 * single entry otherwise; and a dash for no value. Dates, ratings and durations read as the
 * cards show them.
 */
export function formatResult(
	result: Pick<NodeMeasureResponse, 'value' | 'currencies'>,
	field: FieldInfo | undefined
): ShownValue[] {
	if (result.currencies.length > 0) {
		return result.currencies.map((c) => ({
			text: formatMoney(c.value, c.currency),
			currency: c.currency
		}));
	}
	const value = result.value;
	if (value === null || value === undefined) return [{ text: '–' }];
	if (typeof value === 'string')
		return [{ text: field ? (formatFieldValue(field, value) ?? value) : value }];
	// A count of places is a plain number, not a place.
	if (field && field.kind !== 'number' && field.kind !== 'location') {
		const text = formatFieldValue(field, value);
		if (text !== null && field.kind !== 'rating') return [{ text }];
	}
	return [{ text: NUMBER.format(value) }];
}

/** The field a total reads, for formatting its result. */
export function totalField(total: Total, catalogue: Catalogue): FieldInfo | undefined {
	return fieldFor(catalogue, total);
}
