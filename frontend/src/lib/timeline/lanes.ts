import type {
	EdgeTypeResponse,
	NodeTypeResponse,
	TimelineEventResponse,
	TimelineLaneCountResponse,
	TimelineLanesSchema
} from '$lib/api/client';
import { buildCatalogue } from '$lib/query/fields';
import { readPropMeta } from '$lib/schema-meta';
import { PLACE_PARTS, type PlacePart } from '$lib/totals';

// A timeline split into lanes: one per person who signed, artist, venue, type, tag or value. The
// server says which lanes each event is in and how many each lane has; which lanes get a column
// of their own, in what order, is chosen here and kept with the rest of the timeline's choices.

export type LaneLayout = 'columns' | 'bands' | 'one';
const LAYOUTS: readonly LaneLayout[] = ['columns', 'bands', 'one'];
/** A layout as an address or a select gives it; side by side for one it cannot be. */
export const readLayout = (value: string | null): LaneLayout =>
	LAYOUTS.find((layout) => layout === value) ?? 'columns';
export type LaneOrder = 'busiest' | 'name' | 'earliest' | 'own';

/** How a timeline is split into lanes. */
export interface LaneChoice {
	/** What splits it, as `laneBy` reads it: `type`, `tag`, `related:signed-by:out`, `field:gig:venue:city`. */
	by: string;
	layout: LaneLayout;
	order: LaneOrder;
	/** The keys of the lanes chosen to be shown, in the person's own order; the busiest if none. */
	shown: string[];
	/** The most lanes side by side. */
	most: number;
	/** A lane for the events in lanes not shown. */
	rest: boolean;
	/** A lane for the events in none. */
	none: boolean;
}

export const MOST_LANES = 12;
export const LANE_ORDERS: Record<LaneOrder, string> = {
	busiest: 'Busiest first',
	name: 'A to Z',
	earliest: 'Earliest first',
	own: 'Your order'
};

export const newLanes = (by: string): LaneChoice => ({
	by,
	layout: 'columns',
	order: 'busiest',
	shown: [],
	most: 4,
	rest: true,
	none: true
});

type Direction = 'out' | 'in' | 'any';
const isDirection = (value: string): value is Direction => ['out', 'in', 'any'].includes(value);
const isPart = (value: string): value is PlacePart =>
	(PLACE_PARTS as readonly string[]).includes(value);

/** What splits a timeline, as the server takes it; null for what is not a way to split one. */
export function laneBy(by: string): TimelineLanesSchema | null {
	const [axis, ...rest] = by.split(':');
	if ((axis === 'type' || axis === 'tag') && rest.length === 0) return { by: axis };
	if (axis === 'related' && rest.length === 2 && rest[0] && isDirection(rest[1])) {
		return { by: 'related', relationship: rest[0], direction: rest[1] };
	}
	if (axis === 'field' && (rest.length === 2 || rest.length === 3) && rest[0] && rest[1]) {
		const [type, key, part] = rest;
		if (part !== undefined && !isPart(part)) return null;
		return { by: 'field', type, key, ...(part ? { part } : {}) };
	}
	return null;
}

/** The token `laneBy` reads, for what a saved view keeps. */
export function laneToken(by: Partial<TimelineLanesSchema> & { by: string }): string | null {
	if (by.by === 'type' || by.by === 'tag') return by.by;
	if (by.by === 'related' && by.relationship) {
		return `related:${by.relationship}:${by.direction ?? 'any'}`;
	}
	if (by.by === 'field' && by.type && by.key) {
		return `field:${by.type}:${by.key}${by.part ? `:${by.part}` : ''}`;
	}
	return null;
}

const ORDERS = Object.keys(LANE_ORDERS) as LaneOrder[];

/** The lanes an address holds, or null for none. */
export function readLanes(params: URLSearchParams): LaneChoice | null {
	const by = params.get('lanes') ?? '';
	if (!laneBy(by)) return null;
	const order = params.get('lane-order') ?? '';
	const most = Number(params.get('lane-most'));
	return {
		by,
		layout: readLayout(params.get('lane-layout')),
		order: ORDERS.includes(order as LaneOrder) ? (order as LaneOrder) : 'busiest',
		shown: (params.get('lane-shown') ?? '')
			.split(',')
			.filter(Boolean)
			.map((key) => decodeURIComponent(key)),
		most: Number.isInteger(most) && most >= 1 && most <= MOST_LANES ? most : 4,
		rest: params.get('lane-rest') !== 'no',
		none: params.get('lane-none') !== 'no'
	};
}

/** The lanes as an address holds them, an empty one taken out. */
export function laneParams(lanes: LaneChoice | null): Record<string, string> {
	if (!lanes) {
		return {
			lanes: '',
			'lane-layout': '',
			'lane-order': '',
			'lane-shown': '',
			'lane-most': '',
			'lane-rest': '',
			'lane-none': ''
		};
	}
	return {
		lanes: lanes.by,
		'lane-layout': lanes.layout === 'columns' ? '' : lanes.layout,
		'lane-order': lanes.order === 'busiest' ? '' : lanes.order,
		'lane-shown': lanes.shown.map((key) => encodeURIComponent(key)).join(','),
		'lane-most': lanes.most === 4 ? '' : String(lanes.most),
		'lane-rest': lanes.rest ? '' : 'no',
		'lane-none': lanes.none ? '' : 'no'
	};
}

/** One way to split a timeline, for a list to choose from. */
export interface LaneOption {
	value: string;
	label: string;
	group: 'Item' | 'Connected item' | 'Field' | 'Place';
}

const GROUPABLE = new Set(['choice', 'multichoice', 'boolean', 'text']);
const PART_NAMES: Record<PlacePart, string> = {
	country: 'country',
	region: 'region',
	city: 'town or city'
};

/** The ways the items' types and connection types can split a timeline. */
export function laneOptions(
	itemTypes: readonly NodeTypeResponse[],
	relationships: readonly EdgeTypeResponse[]
): LaneOption[] {
	const options: LaneOption[] = [
		{ value: 'type', label: 'Item type', group: 'Item' },
		{ value: 'tag', label: 'Tag', group: 'Item' }
	];
	for (const type of [...relationships].sort((a, b) => a.label.localeCompare(b.label))) {
		if (!type.directional) {
			options.push({
				value: `related:${type.slug}:any`,
				label: type.label,
				group: 'Connected item'
			});
			continue;
		}
		options.push({ value: `related:${type.slug}:out`, label: type.label, group: 'Connected item' });
		if (type.reverse_label) {
			options.push({
				value: `related:${type.slug}:in`,
				label: type.reverse_label,
				group: 'Connected item'
			});
		}
	}
	const byType = new Map(itemTypes.map((t) => [t.slug, t]));
	for (const field of buildCatalogue(itemTypes).fields) {
		const type = byType.get(field.type);
		const own = (type?.effective_schema ?? type?.attributes_schema) as
			{ properties?: Record<string, unknown> } | null | undefined;
		const raw = own?.properties?.[field.key];
		const parent = type?.parent ? byType.get(type.parent) : undefined;
		const inherited = (
			(parent?.effective_schema ?? parent?.attributes_schema) as
				{ properties?: Record<string, unknown> } | null | undefined
		)?.properties?.[field.key];
		if (field.subKey || field.archived || inherited || !raw) continue;
		if (readPropMeta(raw as Parameters<typeof readPropMeta>[0]).kind === 'computed') continue;
		const named = `${field.typeLabel}: ${field.label}`;
		if (GROUPABLE.has(field.kind)) {
			options.push({ value: `field:${field.type}:${field.key}`, label: named, group: 'Field' });
		} else if (field.kind === 'location') {
			for (const part of PLACE_PARTS) {
				options.push({
					value: `field:${field.type}:${field.key}:${part}`,
					label: `${named}, by ${PART_NAMES[part]}`,
					group: 'Place'
				});
			}
		}
	}
	return options;
}

/** What a lane is called. */
export function laneName(
	lane: { key: string | null; label?: string | null },
	by: string,
	itemTypes: readonly NodeTypeResponse[],
	options: readonly LaneOption[]
): string {
	const way = options.find((option) => option.value === by)?.label ?? 'it';
	if (lane.key === null) {
		if (by.startsWith('related:')) return `${way} no one`;
		if (by === 'type') return 'No type';
		if (by === 'tag') return 'No tag';
		const field = way.includes(': ') ? way.slice(way.indexOf(': ') + 2) : way;
		return `No ${field.replace(/, by .*$/, '')}`;
	}
	if (lane.label) return lane.label;
	if (by === 'type') return itemTypes.find((t) => t.slug === lane.key)?.label ?? lane.key;
	if (lane.key === 'true') return 'Yes';
	if (lane.key === 'false') return 'No';
	return lane.key;
}

/** The lanes in the order chosen. */
export function inOrder(
	lanes: readonly TimelineLaneCountResponse[],
	choice: LaneChoice,
	name: (lane: TimelineLaneCountResponse) => string
): TimelineLaneCountResponse[] {
	const named = lanes.filter((lane) => lane.key !== null);
	if (choice.order === 'name') {
		return [...named].sort((a, b) => name(a).localeCompare(name(b), 'en-GB'));
	}
	if (choice.order === 'earliest') {
		return [...named].sort((a, b) => (a.first < b.first ? -1 : a.first > b.first ? 1 : 0));
	}
	if (choice.order === 'own' && choice.shown.length) {
		const place = (lane: TimelineLaneCountResponse) => {
			const at = choice.shown.indexOf(lane.key ?? '');
			return at < 0 ? Infinity : at;
		};
		return [...named].sort((a, b) => place(a) - place(b));
	}
	return named;
}

/** A column of lanes: one lane, the rest of them, or the events in none. */
export type Column =
	| { kind: 'lane'; key: string; name: string; count: number }
	| { kind: 'rest'; name: string; lanes: number }
	| { kind: 'none'; name: string; count: number };

export const columnKey = (column: Column): string =>
	column.kind === 'lane' ? `lane:${column.key}` : column.kind;

/** The columns shown, in order: the chosen lanes, then the rest, then the events in none. */
export function columnsOf(
	lanes: readonly TimelineLaneCountResponse[],
	more: number,
	choice: LaneChoice,
	name: (lane: TimelineLaneCountResponse) => string
): Column[] {
	const ordered = inOrder(lanes, choice, name);
	const chosen = choice.shown.length
		? ordered.filter((lane) => choice.shown.includes(lane.key ?? ''))
		: ordered;
	const own = chosen.slice(0, choice.most);
	const left = ordered.filter((lane) => !own.includes(lane));
	const columns: Column[] = own.map((lane) => ({
		kind: 'lane',
		key: lane.key ?? '',
		name: name(lane),
		count: lane.count
	}));
	if (choice.rest && (left.length > 0 || more > 0)) {
		columns.push({
			kind: 'rest',
			name: 'Everything else',
			// Not a count of dates: an event can be in several of these lanes, or in lanes not read.
			lanes: left.length + more
		});
	}
	const none = lanes.find((lane) => lane.key === null);
	if (choice.none && none) {
		columns.push({ kind: 'none', name: name(none), count: none.count });
	}
	return columns;
}

/** The columns an event is in. */
export function placesOf(event: TimelineEventResponse, columns: readonly Column[]): Column[] {
	const keys = event.lanes.map((lane) => lane.key);
	const own = new Set(columns.flatMap((c) => (c.kind === 'lane' ? [c.key] : [])));
	return columns.filter((column) => {
		if (column.kind === 'lane') return keys.includes(column.key);
		if (column.kind === 'none') return keys.length === 0 || keys.every((key) => key === null);
		return keys.some((key) => key !== null && !own.has(key));
	});
}

/** Which events the server is to keep, for one column alone. */
export function keepFor(
	column: Column,
	columns: readonly Column[]
): Pick<TimelineLanesSchema, 'only' | 'beyond'> {
	if (column.kind === 'lane') return { only: [column.key] };
	if (column.kind === 'none') return { only: [null] };
	return { beyond: columns.flatMap((c) => (c.kind === 'lane' ? [c.key] : [])) };
}
