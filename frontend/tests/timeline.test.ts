import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import periodContract from '$shared/contracts/timeline-periods.json';
import type { TimelineEventResponse } from '$lib/api/client';
import { hasConnectedDates, setConnectedDates } from '$lib/timeline/connected';
import {
	connectionParams,
	isShown,
	NONE_SHOWN,
	setShownFor,
	shownFor,
	toggled
} from '$lib/timeline/details';
import {
	barsFor,
	countLine,
	countWithin,
	eventKey,
	eventWords,
	fieldChoices,
	kindKey,
	moreLine,
	pathTo,
	periodName,
	readDetails,
	readField,
	readPeriod,
	timelineChoices,
	spanOf,
	undatedLine,
	underHeadings
} from '$lib/timeline/words';

const item = (id: string) => ({ id, name: id, type: null });
const POSTER = item('poster');
const RIDLEY = item('ridley');
const TYPES = [
	{ slug: 'signed-by', label: 'Signed by', reverse_label: 'Signed', directional: true },
	{ slug: 'part-of', label: 'Part of', directional: true },
	{ slug: 'met', label: 'Met', directional: false }
];

function own(date: string, label = 'Released', key = 'released'): TimelineEventResponse {
	return {
		date,
		field: { on: 'item', type: 'film', key, sub_key: '', label },
		position: 0,
		item: POSTER,
		other: null,
		connection_id: null,
		through: null,
		attributes: {},
		connections: [],
		lanes: []
	};
}
function joined(type: string, date = '2019-10-12'): TimelineEventResponse {
	return {
		date,
		field: { on: 'connection', type, key: 'signed_on', sub_key: '', label: 'Signed on' },
		position: 0,
		item: POSTER,
		other: RIDLEY,
		connection_id: 'c',
		through: null,
		attributes: {},
		connections: [],
		lanes: []
	};
}
const read = (event: TimelineEventResponse, about: string | null) => {
	const { subject, what, object } = eventWords(event, TYPES, about);
	return [subject?.name, what, object?.name].filter(Boolean).join(' ');
};

describe('an event in words', () => {
	it('names both ends, unless the timeline is about one of them', () => {
		expect(read(joined('signed-by'), null)).toBe('poster Signed by ridley');
		expect(read(joined('signed-by'), 'poster')).toBe('Signed by ridley');
		expect(read(joined('signed-by'), 'ridley')).toBe('Signed poster');
	});

	it('reads the other way where the type has no word for it', () => {
		expect(read(joined('part-of'), 'ridley')).toBe('Part of (other way round) poster');
		expect(read(joined('met'), 'ridley')).toBe('Met poster');
		expect(read(joined('gone'), 'ridley')).toBe('gone (other way round) poster');
		expect(read(joined('gone'), 'poster')).toBe('gone ridley');
	});

	it("says what an item's own date is", () => {
		expect(read(own('1979'), null)).toBe('poster Released');
		expect(read(own('1979'), 'poster')).toBe('Released');
		expect(eventWords(joined('signed-by'), TYPES).detail).toBe('Signed on');
		expect(eventWords(own('1979'), TYPES).detail).toBeNull();
	});

	it('does not say twice what a date is called', () => {
		const event = joined('signed-by');
		event.field.label = 'signed by';
		expect(eventWords(event, TYPES).detail).toBeNull();
		expect(eventWords(event, TYPES, 'ridley').detail).toBe('signed by');
	});

	it('reads the date of a connected item through its connection', () => {
		const words = (type: string, outgoing: boolean) => {
			const event = { ...own('2015', 'Date'), item: item('gig'), through: { type, outgoing } };
			const { subject, what, object, detail } = eventWords(event, TYPES, 'ridley');
			return [subject, what, object?.name, detail];
		};
		expect(words('signed-by', true)).toEqual([null, 'Signed by', 'gig', 'Date']);
		expect(words('signed-by', false)).toEqual([null, 'Signed', 'gig', 'Date']);
	});

	it('tells each date of one item from the others', () => {
		const events = [own('1979'), own('1979', 'Shown', 'shown'), joined('signed-by')];
		expect(new Set(events.map(eventKey)).size).toBe(3);
	});
});

describe('dates of connected items', () => {
	const stored = new Map<string, string>();
	beforeEach(() => {
		stored.clear();
		vi.stubGlobal('localStorage', {
			getItem: (key: string) => stored.get(key) ?? null,
			setItem: (key: string, value: string) => void stored.set(key, value)
		});
	});
	afterEach(() => vi.unstubAllGlobals());

	it('are chosen for each type of item, and one with none', () => {
		expect(hasConnectedDates('person')).toBe(false);
		setConnectedDates('person', true);
		setConnectedDates(null, true);
		expect([hasConnectedDates('person'), hasConnectedDates('film')]).toEqual([true, false]);
		setConnectedDates('person', false);
		expect([hasConnectedDates('person'), hasConnectedDates(null)]).toEqual([false, true]);
	});

	it('are left out where what is stored makes no sense', () => {
		setConnectedDates(null, true);
		for (const odd of ['{oops', '{}', 'null']) {
			for (const key of stored.keys()) stored.set(key, odd);
			expect(hasConnectedDates(null)).toBe(false);
		}
	});

	it('say every connection under an event but those unticked', () => {
		const at = { type: 'at', outgoing: true };
		expect(shownFor('signature')).toEqual({ every: true, kinds: [] });
		setShownFor('signature', { every: true, kinds: [at] });
		setShownFor(null, { every: true, kinds: [at] });
		expect(shownFor('signature')).toEqual({ every: true, kinds: [at] });
		expect(shownFor('film')).toEqual({ every: true, kinds: [] });
		setShownFor('signature', { every: true, kinds: [] });
		expect(shownFor('signature').kinds).toEqual([]);
		expect(shownFor(null).kinds).toEqual([at]);
	});

	it('keep only the connections that make sense', () => {
		setShownFor('a', { every: true, kinds: [{ type: 'x', outgoing: true }] });
		const [key] = [...stored.keys()].filter((k) => k.endsWith('timeline-details-hidden'));
		stored.set(key, '{"a": [{"type": "at", "outgoing": true}, {"type": 1}], "b": 2}');
		expect([shownFor('a').kinds, shownFor('b').kinds]).toEqual([
			[{ type: 'at', outgoing: true }],
			[]
		]);
		for (const odd of ['{oops', '[]', 'null']) {
			stored.set(key, odd);
			expect(shownFor('a').kinds).toEqual([]);
		}
	});
});

describe('the connections under an event', () => {
	it('are told apart by type and way round, and say how many more there are', () => {
		expect(kindKey({ type: 'at', outgoing: true })).toBe('to:at');
		expect(kindKey({ type: 'at', outgoing: false })).toBe('from:at');
		expect(moreLine(3, 3)).toBeNull();
		expect(moreLine(3, 1204)).toBe('and 1,201 more');
	});

	it('are read from an address, each once, without what makes no sense', () => {
		expect(readDetails('to:at,from:signed-by,to:at,up:x,to:,bare,from:a:b')).toEqual([
			{ type: 'at', outgoing: true },
			{ type: 'signed-by', outgoing: false },
			{ type: 'a:b', outgoing: false }
		]);
		expect(readDetails(null)).toEqual([]);
		expect(timelineChoices(new URLSearchParams('details=to:at')).details).toEqual([
			{ type: 'at', outgoing: true }
		]);
	});

	it('are every kind but some, or only some, ticked one at a time', () => {
		const at = { type: 'at', outgoing: true };
		const by = { type: 'by', outgoing: false };
		const allBut = toggled({ every: true, kinds: [] }, at, false);
		expect(allBut).toEqual({ every: true, kinds: [at] });
		expect([isShown(allBut, at), isShown(allBut, by)]).toEqual([false, true]);
		expect(toggled(allBut, at, true)).toEqual({ every: true, kinds: [] });
		const only = toggled(NONE_SHOWN, by, true);
		expect([isShown(only, at), isShown(only, by)]).toEqual([false, true]);
		expect(toggled(only, by, false)).toEqual(NONE_SHOWN);
		expect(connectionParams(allBut)).toEqual({ connections: 'every', without_connections: [at] });
		expect(connectionParams(only)).toEqual({ connections: [by] });
	});
});

describe('periods', () => {
	it('are named, read from an address and given ends', () => {
		expect(periodName('1980s')).toBe('1980s');
		expect(periodName('1984')).toBe('1984');
		for (const good of periodContract.valid) expect(readPeriod(good)).toBe(good);
		for (const bad of [...periodContract.invalid, null]) expect(readPeriod(bad)).toBeNull();
		expect(spanOf(null)).toEqual({});
		expect(spanOf('1980s')).toEqual({ start: '1980', end: '1989' });
		expect(spanOf('1984-03')).toEqual({ start: '1984-03', end: '1984-03' });
		expect(pathTo('1984-03')).toEqual(['1980s', '1984', '1984-03']);
		expect(pathTo(null)).toEqual([]);
	});

	const months = [
		{ start: '1979', count: 1 },
		{ start: '1979-05', count: 2 },
		{ start: '1986-07', count: 1 },
		{ start: '2023-05', count: 3 }
	];

	it('are drawn by decade when there are many years, with the empty ones between', () => {
		expect(barsFor(months, null)).toEqual([
			{ period: '1970s', count: 3 },
			{ period: '1980s', count: 1 },
			{ period: '1990s', count: 0 },
			{ period: '2000s', count: 0 },
			{ period: '2010s', count: 0 },
			{ period: '2020s', count: 3 }
		]);
	});

	it('are drawn by year when there are few, or within a decade', () => {
		const few = barsFor(months.slice(0, 3), null);
		expect(few.map((bar) => bar.period)).toEqual(
			Array.from({ length: 8 }, (_, n) => String(1979 + n))
		);
		expect(few[0].count).toBe(3);
		const decade = barsFor(months, '1980s');
		expect(decade).toHaveLength(10);
		expect(decade[6]).toEqual({ period: '1986', count: 1 });
	});

	it('leave out the empty decades when one date is far from the rest', () => {
		const bars = barsFor([{ start: '0117', count: 1 }, ...months], null);
		expect(bars.map((bar) => bar.period)).toEqual(['0110s', '1970s', '1980s', '2020s']);
	});

	it('are drawn by month within a year, and not at all within a month', () => {
		const year = barsFor(months, '1979');
		expect(year).toHaveLength(12);
		expect(year[4]).toEqual({ period: '1979-05', count: 2 });
		expect(barsFor(months, '1979-05')).toEqual([]);
		expect(barsFor([], null)).toEqual([]);
	});

	it('count what is in them, a year on its own with its year', () => {
		expect(countWithin(months, null)).toBe(7);
		expect(countWithin(months, '1970s')).toBe(3);
		expect(countWithin(months, '1979')).toBe(3);
		expect(countWithin(months, '1979-05')).toBe(2);
		expect(countLine(1, null)).toBe('1 date');
		expect(countLine(3, '1970s')).toBe('3 dates in the 1970s');
		expect(countLine(3, '1979')).toBe('3 dates in 1979');
		expect(undatedLine(1, false)).toBe('1 item has no date');
		expect(undatedLine(2, false, 'Printed')).toBe('2 items have no “Printed” date');
		expect(undatedLine(1000, true)).toBe('More than 1,000 items have no date');
	});

	it('head the events in them: by year, or by month within a year', () => {
		const events = [own('1979'), own('1979-05-25'), own('1979-05'), own('1986-07-18')];
		const heads = (within: string | null) =>
			underHeadings(events, within).map((group) => [group.period, group.events.length]);
		expect(heads(null)).toEqual([
			['1979', 3],
			['1986', 1]
		]);
		expect(heads('1979').slice(0, 2)).toEqual([
			['1979', 1],
			['1979-05', 2]
		]);
	});
});

describe('which dates', () => {
	const field = (on: 'item' | 'connection', type: string, key: string, label: string) => ({
		on,
		type,
		key,
		sub_key: '',
		label
	});

	it('are each offered once, by name, and by whose where two share one', () => {
		const choices = fieldChoices(
			[
				field('item', 'film', 'released', 'Released'),
				field('item', 'album', 'released', 'Released'),
				field('item', 'film', 'on', 'Date'),
				field('connection', 'signed-by', 'on', 'Date')
			],
			TYPES
		);
		expect(choices).toEqual([
			{ value: 'item/on/', label: 'Date (items)' },
			{ value: 'connection/on/', label: 'Date (Signed by)' },
			{ value: 'item/released/', label: 'Released' }
		]);
	});

	it('are not named after one type when several share them', () => {
		const choices = fieldChoices(
			[
				field('item', 'film', 'on', 'Date'),
				field('connection', 'signed-by', 'on', 'Date'),
				field('connection', 'bought-from', 'on', 'Date'),
				field('item', 'film', 'out', 'Released'),
				field('item', 'play', 'out', 'Premiered')
			],
			TYPES
		);
		expect(choices.map((choice) => choice.label)).toEqual([
			'Date (connections)',
			'Date (items)',
			'Premiered / Released'
		]);
	});

	it('are the same choice with or without the last slash', () => {
		const params = new URLSearchParams('date=item/released');
		expect(timelineChoices(params).field).toBe('item/released/');
	});

	it('are read back from an address', () => {
		expect(readField('item/shown/on')).toEqual({ on: 'item', key: 'shown', sub_key: 'on' });
		expect(readField('connection/signed_on/')).toEqual({
			on: 'connection',
			key: 'signed_on',
			sub_key: ''
		});
		for (const bad of ['', null, 'item', 'item//', 'person/a/', 'item/a/b/c']) {
			expect(readField(bad)).toBeNull();
		}
	});
});
