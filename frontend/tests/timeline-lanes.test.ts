import { describe, expect, it } from 'vitest';
import type {
	EdgeTypeResponse,
	NodeTypeResponse,
	TimelineEventResponse,
	TimelineLaneCountResponse
} from '$lib/api/client';
import {
	columnsOf,
	inOrder,
	keepFor,
	laneBy,
	laneName,
	laneOptions,
	laneParams,
	laneToken,
	newLanes,
	placesOf,
	readLanes,
	type LaneChoice
} from '$lib/timeline/lanes';
import { NO_CHOICES, choiceParams, timelineChoices } from '$lib/timeline/words';

const lane = (key: string | null, count: number, first = '1980', label?: string) =>
	({ key, label: label ?? key, count, first, last: '2020' }) as TimelineLaneCountResponse;
const LANES = [
	lane('ridley', 7, '1982', 'Ridley Scott'),
	lane('harrison', 4, '1977', 'Harrison Ford'),
	lane('sigourney', 4, '1979', 'Sigourney Weaver'),
	lane('james', 2, '1986', 'James Cameron'),
	lane(null, 9)
];
const name = (l: { key: string | null; label?: string | null }) => l.label ?? 'none';
const SIGNED = 'related:signed-by:out';

const event = (...keys: (string | null)[]) =>
	({ lanes: keys.map((key) => ({ key, label: key })) }) as TimelineEventResponse;

describe('what splits a timeline', () => {
	it('is read from its token, and back', () => {
		expect(laneBy('type')).toEqual({ by: 'type' });
		expect(laneBy('tag')).toEqual({ by: 'tag' });
		expect(laneBy(SIGNED)).toEqual({
			by: 'related',
			relationship: 'signed-by',
			direction: 'out'
		});
		expect(laneBy('field:gig:venue:city')).toEqual({
			by: 'field',
			type: 'gig',
			key: 'venue',
			part: 'city'
		});
		expect(laneBy('field:film:format')).toEqual({ by: 'field', type: 'film', key: 'format' });
		for (const by of [
			'',
			'type:x',
			'related:x',
			'related:x:up',
			'field:a',
			'field:a:b:moon',
			'x'
		]) {
			expect(laneBy(by)).toBeNull();
		}
		for (const by of ['type', 'tag', SIGNED, 'field:gig:venue:city', 'field:film:format']) {
			expect(laneToken(laneBy(by)!)).toBe(by);
		}
		expect(laneToken({ by: 'related', relationship: 'met' })).toBe('related:met:any');
		expect(laneToken({ by: 'related' })).toBeNull();
		expect(laneToken({ by: 'field', type: 'gig' })).toBeNull();
	});

	it('is kept in the address with how it is shown', () => {
		const lanes: LaneChoice = {
			by: SIGNED,
			layout: 'one',
			order: 'own',
			shown: ['a,b', 'c'],
			most: 6,
			rest: false,
			none: false
		};
		const params = new URLSearchParams(choiceParams({ ...NO_CHOICES, lanes, lane: 'rest' }));
		expect(timelineChoices(params)).toMatchObject({ lanes, lane: 'rest' });
		const plain = new URLSearchParams(choiceParams({ ...NO_CHOICES, lanes: newLanes('tag') }));
		expect([...plain.entries()].filter(([, v]) => v)).toEqual([['lanes', 'tag']]);
		expect(readLanes(plain)).toEqual(newLanes('tag'));
		expect(Object.values(laneParams(null)).every((v) => v === '')).toBe(true);
		expect(choiceParams({ ...NO_CHOICES, lane: 'rest' }).lane).toBe('');
	});

	it('falls back to its defaults where the address says what it cannot be', () => {
		const params = new URLSearchParams({
			lanes: 'tag',
			'lane-order': 'shuffled',
			'lane-most': '40',
			'lane-layout': 'sideways'
		});
		expect(readLanes(params)).toEqual(newLanes('tag'));
		expect(readLanes(new URLSearchParams({ lanes: 'nothing' }))).toBeNull();
	});
});

describe('the ways to split one', () => {
	const types = [
		{
			slug: 'gig',
			label: 'Gig',
			parent: null,
			effective_schema: {
				properties: {
					venue: { type: 'object', 'x-menagerist': { kind: 'location' } },
					kind: { type: 'string', enum: ['Festival', 'Club'], 'x-menagerist': { kind: 'choice' } },
					rating: { type: 'number', 'x-menagerist': { kind: 'rating' } },
					old: { type: 'string', 'x-menagerist': { kind: 'text', archived: true } },
					age: { type: 'number', 'x-menagerist': { kind: 'computed', result: 'number' } }
				}
			}
		},
		{
			slug: 'festival',
			label: 'Festival',
			parent: 'gig',
			effective_schema: {
				properties: {
					kind: { type: 'string', enum: ['Festival'], 'x-menagerist': { kind: 'choice' } },
					camping: { type: 'boolean', 'x-menagerist': { kind: 'boolean' } }
				}
			}
		}
	] as unknown as NodeTypeResponse[];
	const relationships = [
		{ slug: 'signed-by', label: 'Signed by', reverse_label: 'Signed', directional: true },
		{ slug: 'performed-by', label: 'Performed by', reverse_label: null, directional: true },
		{ slug: 'met', label: 'Met', directional: false }
	] as unknown as EdgeTypeResponse[];

	it('are an item, a connected item, a field or a place', () => {
		const options = laneOptions(types, relationships);
		expect(options.map((o) => [o.group, o.value, o.label])).toEqual([
			['Item', 'type', 'Item type'],
			['Item', 'tag', 'Tag'],
			['Connected item', 'related:met:any', 'Met'],
			['Connected item', 'related:performed-by:out', 'Performed by'],
			['Connected item', 'related:signed-by:out', 'Signed by'],
			['Connected item', 'related:signed-by:in', 'Signed'],
			['Place', 'field:gig:venue:country', 'Gig: venue, by country'],
			['Place', 'field:gig:venue:region', 'Gig: venue, by region'],
			['Place', 'field:gig:venue:city', 'Gig: venue, by town or city'],
			['Field', 'field:gig:kind', 'Gig: kind'],
			['Field', 'field:festival:camping', 'Festival: camping']
		]);
	});

	it('name their lanes, and the lane of what is in none', () => {
		const options = laneOptions(types, relationships);
		const called = (key: string | null, by: string, label?: string) =>
			laneName({ key, label }, by, types, options);
		expect(called(null, SIGNED)).toBe('Signed by no one');
		expect(called(null, 'type')).toBe('No type');
		expect(called(null, 'tag')).toBe('No tag');
		expect(called(null, 'field:gig:kind')).toBe('No kind');
		expect(called(null, 'field:gig:venue:city')).toBe('No venue');
		expect(called('r', SIGNED, 'Ridley Scott')).toBe('Ridley Scott');
		expect(called('gig', 'type')).toBe('Gig');
		expect(called('other', 'type')).toBe('other');
		expect(called('true', 'field:festival:camping')).toBe('Yes');
		expect(called('false', 'field:festival:camping')).toBe('No');
		expect(called('Club', 'field:gig:kind')).toBe('Club');
		expect(called(null, 'field:x:y', undefined)).toBe('No it');
	});
});

describe('lanes in columns', () => {
	const choice = newLanes(SIGNED);

	it('come in the order chosen', () => {
		const keys = (order: LaneChoice['order'], shown: string[] = []) =>
			inOrder(LANES, { ...choice, order, shown }, name).map((l) => l.key);
		expect(keys('busiest')).toEqual(['ridley', 'harrison', 'sigourney', 'james']);
		expect(keys('name')).toEqual(['harrison', 'james', 'ridley', 'sigourney']);
		expect(keys('earliest')).toEqual(['harrison', 'sigourney', 'ridley', 'james']);
		expect(keys('own', ['james', 'harrison'])).toEqual([
			'james',
			'harrison',
			'ridley',
			'sigourney'
		]);
		expect(keys('own')).toEqual(['ridley', 'harrison', 'sigourney', 'james']);
		const tied = [lane('b', 1, '1980'), lane('a', 1, '1980')];
		expect(inOrder(tied, { ...choice, order: 'earliest' }, name).map((l) => l.key)).toEqual([
			'b',
			'a'
		]);
	});

	it('are the most chosen, then everything else, then those in none', () => {
		const columns = columnsOf(LANES, 0, { ...choice, most: 2 }, name);
		expect(columns.map((c) => [c.kind, c.name, 'count' in c ? c.count : null])).toEqual([
			['lane', 'Ridley Scott', 7],
			['lane', 'Harrison Ford', 4],
			['rest', 'Everything else', null],
			['none', 'none', 9]
		]);
		expect(columns[2]).toMatchObject({ lanes: 2 });
		const chosen = columnsOf(LANES, 3, { ...choice, shown: ['james'], rest: true }, name);
		expect(chosen.map((c) => c.name)).toEqual(['James Cameron', 'Everything else', 'none']);
		expect(chosen[1]).toMatchObject({ lanes: 6 });
		const bare = columnsOf(LANES, 0, { ...choice, rest: false, none: false }, name);
		expect(bare.map((c) => c.kind)).toEqual(['lane', 'lane', 'lane', 'lane']);
		expect(columnsOf([lane(null, 2)], 0, choice, name).map((c) => c.kind)).toEqual(['none']);
	});

	it('hold each event in every column it is in', () => {
		const columns = columnsOf(LANES, 0, { ...choice, most: 2 }, name);
		const places = (...keys: (string | null)[]) =>
			placesOf(event(...keys), columns).map((c) => c.name);
		expect(places('ridley', 'harrison')).toEqual(['Ridley Scott', 'Harrison Ford']);
		expect(places('ridley', 'james')).toEqual(['Ridley Scott', 'Everything else']);
		expect(places('james')).toEqual(['Everything else']);
		expect(places(null)).toEqual(['none']);
		expect(places()).toEqual(['none']);
	});

	it('are read one at a time by what the server keeps', () => {
		const columns = columnsOf(LANES, 0, { ...choice, most: 2 }, name);
		expect(columns.map((c) => keepFor(c, columns))).toEqual([
			{ only: ['ridley'] },
			{ only: ['harrison'] },
			{ beyond: ['ridley', 'harrison'] },
			{ only: [null] }
		]);
	});
});
