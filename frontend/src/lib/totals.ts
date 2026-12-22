import type {
	NodeAggregateResponse,
	NodeGroupByRequest,
	NodeMeasureRequest,
	NodeMeasureResponse,
	NodeMeasureValueResponse
} from '$lib/api/client';
import { readPropMeta } from '$lib/prop-meta';
import { progressFields } from '$lib/field-progress';
import { formatFieldValue, type Catalogue, type FieldInfo } from '$lib/query/fields';
import type { Query } from '$lib/query/types';

/**
 * Totals shown above a collection's items: sums, averages and extremes of its fields, worked out
 * by `POST /nodes/aggregate`. This file is the pure part: which totals to show when the person
 * has not chosen (money summed, numbers averaged), the words for each, and how a result reads.
 */

export type TotalFunction = 'count' | 'missing' | 'distinct' | 'sum' | 'avg' | 'min' | 'max';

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
	location: ['count', 'missing', 'distinct']
};

/** The "field" that counts items: no field at all, so it is there with or without any types. */
export const ITEMS_KIND = 'items';

/** The "field" that counts connections, as `ITEMS_KIND` counts items. */
export const CONNECTIONS_KIND = 'connections';

/**
 * A progress field's total: "62 of 80", the sum of its done field over the sum of its total
 * field. The server sums number fields, so the strip asks for those two and words the pair.
 */
export const PROGRESS_KIND = 'progress';

const DATE_KINDS = new Set(['date', 'partialdate']);

/** The functions a total of this kind of field can take; none when it cannot be totalled. */
export function functionsFor(kind: string): readonly TotalFunction[] {
	if (kind === PROGRESS_KIND) return ['sum'];
	return kind === ITEMS_KIND || kind === CONNECTIONS_KIND
		? ['count']
		: (FUNCTIONS_BY_KIND[kind] ?? []);
}

/** "Total", "Average", "Lowest", "Highest"; "Earliest" and "Latest" for a date. */
export function functionLabel(fn: string, kind: string | null): string {
	const date = kind !== null && DATE_KINDS.has(kind);
	switch (fn) {
		case 'count':
			return 'With a place';
		case 'missing':
			return 'Without a place';
		case 'distinct':
			return 'Number of countries';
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

/** The parts of a place's address a total can be split by. */
export const PLACE_PARTS = ['country', 'region', 'city'] as const;
export type PlacePart = (typeof PLACE_PARTS)[number];

/**
 * What a total can be split by: item type, tag, where a location field says it is, or (for a
 * total of connections) the connection's own type.
 */
export type Split = 'type' | 'tag' | 'connection' | PlacePart;

/** Most groups a split lists; the rest are folded into "Other" (the server's `other` row). */
export const SPLIT_LIMIT = 5;

const SPLIT_LABELS: Record<Split, string> = {
	type: 'Item type',
	tag: 'Tag',
	connection: 'Connection type',
	country: 'Country',
	region: 'Region',
	city: 'Town or city'
};

export const isSplit = (value: unknown): value is Split =>
	typeof value === 'string' && Object.hasOwn(SPLIT_LABELS, value);

export const isPlacePart = (value: unknown): value is PlacePart =>
	(PLACE_PARTS as readonly unknown[]).includes(value);

export const splitLabel = (by: Split): string => SPLIT_LABELS[by];

/** A location field: one type's, or a saved field across types. */
export type PlaceField = Pick<NodeMeasureRequest, 'type' | 'key' | 'origin'>;

/**
 * A total: a function over one type's field or a saved field, perhaps split. A split by part of
 * an address reads the location field `of`, or the field totalled when there is none.
 */
export type Total = NodeMeasureRequest & { by?: Split; of?: PlaceField };

/** The same total, however its keys were written. */
export function totalKey(total: Total): string {
	return JSON.stringify([
		total.fn,
		total.type ?? null,
		total.key ?? null,
		total.origin ?? null,
		total.on ?? null,
		total.by ?? null,
		total.of?.type ?? null,
		total.of?.key ?? null,
		total.of?.origin ?? null
	]);
}

/** The measure to send the server: how a total is split is asked for apart from what it is. */
export function measureOf(total: Total): NodeMeasureRequest {
	const { by: _by, of: _of, ...measure } = total;
	return measure;
}

/** How the server is asked to group a split total; null for one that is a single figure. */
export function groupOf(total: Total): NodeGroupByRequest | null {
	if (!total.by) return null;
	if (!isPlacePart(total.by)) return { by: total.by };
	const { type, key, origin } = total.of ?? total;
	const field = origin ? { origin } : { type, key };
	return { by: 'field', ...field, part: total.by };
}

/** Each way of grouping asked for, with the totals split that way, in the order first chosen. */
export function splitsOf(
	totals: readonly Total[]
): { group: NodeGroupByRequest; totals: Total[] }[] {
	const found = new Map<string, { group: NodeGroupByRequest; totals: Total[] }>();
	for (const total of totals) {
		const group = groupOf(total);
		if (!group) continue;
		const same = JSON.stringify(group);
		found.set(same, { group, totals: [...(found.get(same)?.totals ?? []), total] });
	}
	return [...found.values()];
}

/** "tag", or for a place the field and the part: "birthplace country". */
export function splitName(total: Total, catalogue: Catalogue): string | null {
	if (!total.by) return null;
	const part = splitLabel(total.by).toLowerCase();
	if (!isPlacePart(total.by)) return part;
	const field = fieldFor(catalogue, { ...(total.of ?? total), fn: 'count' });
	return `${(field?.label ?? 'place').toLowerCase()} ${part}`;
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
function ownFields(catalogue: Pick<Catalogue, 'types' | 'fields'>): FieldInfo[] {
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
	field: Pick<Total, 'type' | 'key' | 'origin' | 'on'>;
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
	for (const field of ownFields(catalogue.connections ?? { types: [], fields: [] })) {
		if (functionsFor(field.kind).length === 0) continue;
		choices.push({
			value: `connections:${field.type}/${field.key}`,
			label: `${field.label} (${field.typeLabel}, connections)`,
			kind: field.kind,
			field: { type: field.type, key: field.key, on: 'connections' }
		});
	}
	choices.sort((a, b) => a.label.localeCompare(b.label, 'en-GB'));
	// Last, so the menu still opens on a field; the only choice when there are no fields yet.
	if (catalogue.connections?.types.length) {
		choices.push({
			value: CONNECTIONS_KIND,
			label: 'Number of connections',
			kind: CONNECTIONS_KIND,
			field: { on: 'connections' }
		});
	}
	choices.push({ value: ITEMS_KIND, label: 'Number of items', kind: ITEMS_KIND, field: {} });
	return choices;
}

function fieldFor(catalogue: Catalogue, total: Total): FieldInfo | undefined {
	if (total.on === 'connections') {
		return catalogue.connections?.fields.find(
			(f) => f.subKey === undefined && f.type === total.type && f.key === total.key
		);
	}
	if (total.origin) return catalogue.fields.find((f) => originOf(f) === total.origin);
	return catalogue.fields.find(
		(f) => f.subKey === undefined && f.type === total.type && f.key === total.key
	);
}

/** The two sums a total of a progress field is made of, or null for any other total. */
export function progressParts(
	total: Total,
	catalogue: Catalogue
): { done: Total; total: Total } | null {
	if (total.fn !== 'sum' || total.on === 'connections' || !total.type) return null;
	const field = fieldFor(catalogue, total);
	const parts = field?.kind === PROGRESS_KIND ? progressFields(field.prop) : null;
	if (!parts) return null;
	return {
		done: { fn: 'sum', type: total.type, key: parts.done },
		total: { fn: 'sum', type: total.type, key: parts.total }
	};
}

/** The totals to ask the server for: a progress total is asked for as its two sums. */
export function measuredTotals(totals: readonly Total[], catalogue: Catalogue): Total[] {
	return uniqueTotals(
		totals.flatMap((total) => {
			const parts = progressParts(total, catalogue);
			return parts ? [parts.done, parts.total] : [total];
		})
	);
}

/** "Total price", "Average rating", or "Items"; the key when the field has gone. */
export function describeTotal(total: Total, catalogue: Catalogue): string {
	const what = total.on === 'connections' ? 'connections' : 'items';
	if (progressParts(total, catalogue)) {
		const name = fieldFor(catalogue, total)?.label ?? total.key ?? 'progress';
		return `${name.charAt(0).toUpperCase()}${name.slice(1)}`;
	}
	if (total.fn === 'count' && !total.key && !total.origin)
		return what === 'connections' ? 'Connections' : 'Items';
	const field = fieldFor(catalogue, total);
	const name = (field?.label ?? total.key ?? 'field').toLowerCase();
	const titled = `${name.charAt(0).toUpperCase()}${name.slice(1)}`;
	if (total.fn === 'count') return `${titled}: ${what} with a place`;
	if (total.fn === 'missing') return `${titled}: ${what} without a place`;
	if (total.fn === 'distinct') return `${titled} countries`;
	const read = `${functionLabel(total.fn, field?.kind ?? null)} ${name}`;
	return what === 'connections' ? `${read} on connections` : read;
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
