import type {
	MapItemResponse,
	TimelineDateFieldResponse,
	TimelineEventResponse,
	TimelinePeriodResponse
} from '$lib/api/client';
import { reverseName } from '$lib/capture-connection';
import { formatPartialDate } from '$lib/format-date';

// What a timeline says, and how its periods are worked out. A period is written as people write
// it in an address: `1980s`, `1984` or `1984-03`.

type RelationshipType = {
	slug: string;
	label: string;
	reverse_label?: string | null;
	directional?: boolean;
};

export interface EventWords {
	/** The item it is about; null where the whole timeline is about it. */
	subject: MapItemResponse | null;
	/** "Signed by", or what an item's own date is called. */
	what: string;
	/** The item at the other end of a connection. */
	object: MapItemResponse | null;
	/** What a connection's date is called, where that says more than `what` does. */
	detail: string | null;
}

/** An event in words, as read from the item the timeline is about, if it is about one. */
export function eventWords(
	event: TimelineEventResponse,
	types: readonly RelationshipType[],
	about: string | null = null
): EventWords {
	const { item, other, field } = event;
	if (!other) {
		return {
			subject: item.id === about ? null : item,
			what: field.label,
			object: null,
			detail: null
		};
	}
	const type = types.find((t) => t.slug === field.type);
	const label = type?.label ?? field.type;
	const detail = field.label;
	if (other.id !== about) {
		return { subject: item.id === about ? null : item, what: label, object: other, detail };
	}
	// One that reads the same both ways has no other name.
	const what = type ? (reverseName(type) ?? label) : `${label} (other way round)`;
	return { subject: null, what, object: item, detail };
}

/** Tells an event from every other: one connection or item can have several dates. */
export const eventKey = (event: TimelineEventResponse): string =>
	[event.connection_id ?? event.item.id, event.field.key, event.field.sub_key, event.position].join(
		'/'
	);

export const decadeOf = (value: string): string => `${value.slice(0, 3)}0s`;

/** "1980s", "1984" or "March 1984". */
export function periodName(period: string, month: 'long' | 'short' = 'long'): string {
	return period.endsWith('s') ? period : formatPartialDate(period, month);
}

/** A period as an address may hold it, or null for one that is not. */
export function readPeriod(value: string | null | undefined): string | null {
	return value && /^(\d{3}0s|\d{4}(-(0[1-9]|1[0-2]))?)$/.test(value) ? value : null;
}

/** From when to when a period is, as the server takes it. */
export function spanOf(period: string | null): { start?: string; end?: string } {
	if (!period) return {};
	if (!period.endsWith('s')) return { start: period, end: period };
	return { start: period.slice(0, 4), end: `${period.slice(0, 3)}9` };
}

/** The period one step wider, and null from a decade. */
export function widerThan(period: string): string | null {
	if (period.endsWith('s')) return null;
	return period.length === 4 ? decadeOf(period) : period.slice(0, 4);
}

/** The periods from the widest to this one, to go back by. */
export function pathTo(period: string | null): string[] {
	const path: string[] = [];
	for (let at = period; at; at = widerThan(at)) path.unshift(at);
	return path;
}

export interface Bar {
	period: string;
	count: number;
}

/** More years than this are shown as decades first, so that a bar is wide enough to press. */
const MOST_YEARS = 25;

const yearsBetween = (first: number, last: number): string[] =>
	Array.from({ length: last - first + 1 }, (_, n) => String(first + n).padStart(4, '0'));

/**
 * The bars to show for what is in view, empty ones between included, from counts by month: all
 * of it by year, or by decade when that is long; a decade by year; a year by month. A month has
 * none, being as close as it goes.
 */
export function barsFor(months: readonly TimelinePeriodResponse[], within: string | null): Bar[] {
	const counted = (periodOf: (start: string) => string) => {
		const counts = new Map<string, number>();
		for (const { start, count } of months) {
			const period = periodOf(start);
			counts.set(period, (counts.get(period) ?? 0) + count);
		}
		return (periods: string[]): Bar[] =>
			periods.map((period) => ({ period, count: counts.get(period) ?? 0 }));
	};
	if (within?.endsWith('s')) {
		const first = Number(within.slice(0, 4));
		return counted((start) => start.slice(0, 4))(yearsBetween(first, first + 9));
	}
	if (within?.length === 4) {
		return counted((start) => start)(
			Array.from({ length: 12 }, (_, n) => `${within}-${String(n + 1).padStart(2, '0')}`)
		);
	}
	if (within || months.length === 0) return [];
	const first = Number(months[0].start.slice(0, 4));
	const last = Number(months[months.length - 1].start.slice(0, 4));
	if (last - first < MOST_YEARS) {
		return counted((start) => start.slice(0, 4))(yearsBetween(first, last));
	}
	const decades = yearsBetween(first, last)
		.map(decadeOf)
		.filter((decade, n, all) => decade !== all[n - 1]);
	return counted(decadeOf)(decades);
}

/** How many dates are in a period; all of them without one. */
export function countWithin(
	months: readonly TimelinePeriodResponse[],
	within: string | null
): number {
	const inside = (start: string) =>
		!within || (within.endsWith('s') ? decadeOf(start) === within : start.startsWith(within));
	return months.reduce((sum, { start, count }) => sum + (inside(start) ? count : 0), 0);
}

/** What an event is listed under: its year, or within a year its month. */
export function headingOf(event: TimelineEventResponse, within: string | null): string {
	return within && !within.endsWith('s') ? event.date.slice(0, 7) : event.date.slice(0, 4);
}

/** Events under one heading each, in the order they came. */
export function underHeadings(
	events: readonly TimelineEventResponse[],
	within: string | null
): { period: string; events: TimelineEventResponse[] }[] {
	const groups: { period: string; events: TimelineEventResponse[] }[] = [];
	for (const event of events) {
		const period = headingOf(event, within);
		const last = groups.at(-1);
		if (last?.period === period) last.events.push(event);
		else groups.push({ period, events: [event] });
	}
	return groups;
}

/** A date field as a choice: the same one on several types is one choice. */
export interface FieldChoice {
	value: string;
	label: string;
}

const fieldValue = (field: Pick<TimelineDateFieldResponse, 'on' | 'key' | 'sub_key'>) =>
	`${field.on}/${field.key}/${field.sub_key}`;

/** The date fields to choose from, by name; two that share a name say whose they are. */
export function fieldChoices(
	fields: readonly TimelineDateFieldResponse[],
	types: readonly RelationshipType[]
): FieldChoice[] {
	const byValue = new Map<string, TimelineDateFieldResponse>();
	for (const field of fields) {
		if (!byValue.has(fieldValue(field))) byValue.set(fieldValue(field), field);
	}
	const names = [...byValue.values()].map((field) => field.label);
	return [...byValue]
		.map(([value, field]) => {
			const shared = names.filter((name) => name === field.label).length > 1;
			const whose =
				field.on === 'connection'
					? (types.find((t) => t.slug === field.type)?.label ?? field.type)
					: 'items';
			return { value, label: shared ? `${field.label} (${whose})` : field.label };
		})
		.sort((a, b) => a.label.localeCompare(b.label));
}

/** The chosen date field, as the server takes it; null for one that is not. */
export function readField(
	value: string | null | undefined
): { on: 'item' | 'connection'; key: string; sub_key: string } | null {
	const [on, key, sub_key = '', ...rest] = (value ?? '').split('/');
	if ((on !== 'item' && on !== 'connection') || !key || rest.length > 0) return null;
	return { on, key, sub_key };
}

const plural = (count: number, one: string, many: string) =>
	`${count.toLocaleString('en-GB')} ${count === 1 ? one : many}`;

/** "12 dates in 1984", or "240 dates". */
export function countLine(count: number, within: string | null): string {
	const dates = plural(count, 'date', 'dates');
	return within ? `${dates} in ${within.endsWith('s') ? 'the ' : ''}${periodName(within)}` : dates;
}

export function undatedLine(count: number, capped: boolean): string {
	const items = plural(count, 'item has', 'items have');
	return `${capped ? 'More than ' : ''}${items} no date`;
}
