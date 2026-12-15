import { describe, expect, it } from 'vitest';
import { decodeQuery, encodeQuery } from '$lib/query/codec';
import {
	canCountConnections,
	withConnectionCount,
	withConnectionCountOp,
	withConnectionDepth,
	withConnectionMode,
	withConnectionSame
} from '$lib/query/builder';
import { describeCondition, type SummaryLookup } from '$lib/query/summary';
import type { Condition, Query } from '$lib/query/types';

const ITEM = '018f5c2e-7b1a-7c3e-9d4f-1a2b3c4d5e6f';
const base = { kind: 'connection', mode: 'exists', relationship: 'bought-from' } as const;

const q = (...children: Condition[]): Query => ({
	v: 1,
	where: { op: 'and', children },
	sort: []
});
const roundTrip = (c: unknown) => decodeQuery(encodeQuery(q(c as Condition)));

const lookup: SummaryLookup = {
	typeLabel: (slug) => slug,
	fieldLabel: (_type, key) => key,
	relationship: () => null,
	itemName: (id) => (id === ITEM ? 'the shop' : null)
};

describe('connection counts in the codec', () => {
	it.each<[string, Condition]>([
		['at least', { ...base, count: 2 }],
		['at most', { ...base, count: 1, count_op: 'lte' }],
		['exactly none', { ...base, count: 0, count_op: 'eq' }],
		['to the same item', { ...base, count: 2, same: true }],
		['to one item', { ...base, mode: 'to', item: ITEM, count: 2 }]
	])('keeps a count %s', (_name, c) => {
		expect(roundTrip(c)?.where?.children[0]).toEqual(c);
	});

	it.each<[string, Record<string, unknown>]>([
		['negative', { count: -1 }],
		['past the limit', { count: 1001 }],
		['a fraction', { count: 1.5 }],
		['a string', { count: '2' }],
		['an unknown comparison', { count: 2, count_op: 'more' }],
		['same that is not a flag', { count: 2, same: 'yes' }],
		['same with none', { count: 0, same: true }],
		['of an absent connection', { mode: 'none', count: 2 }],
		['over several steps', { count: 2, depth: 2, direction: 'out' }],
		['a comparison with no count', { count_op: 'lte' }],
		['same with no count', { same: true }],
		['same to one item', { mode: 'to', item: ITEM, count: 2, same: true }]
	])('rejects a count that is %s', (_name, extra) => {
		const c = { ...base, ...extra };
		expect(roundTrip(c)?.where?.children ?? []).toHaveLength(0);
	});
});

describe('counting connections in the builder', () => {
	it('offers a count one step away, for a connection that is there', () => {
		expect(canCountConnections(base)).toBe(true);
		expect(canCountConnections({ ...base, mode: 'none' })).toBe(false);
		expect(canCountConnections({ ...base, depth: 3, direction: 'out' })).toBe(false);
		expect(canCountConnections({ kind: 'favourite', value: true })).toBe(false);
	});

	it('starts a count at one and clears it with the comparison', () => {
		const counted = withConnectionCountOp(base, 'lte');
		expect(counted).toEqual({ ...base, count: 1, count_op: 'lte' });
		expect(withConnectionCountOp({ ...counted, count: 4, same: true } as Condition, 'eq')).toEqual({
			...base,
			count: 4,
			count_op: 'eq',
			same: true
		});
		expect(withConnectionCountOp({ ...base, count: 4, same: true }, '')).toEqual(base);
	});

	it('keeps the number whole and within the limits', () => {
		const counted: Condition = { ...base, count: 2 };
		expect(withConnectionCount(counted, 3.7)).toMatchObject({ count: 3 });
		expect(withConnectionCount(counted, -4)).toMatchObject({ count: 0 });
		expect(withConnectionCount(counted, Number.NaN)).toMatchObject({ count: 0 });
		expect(withConnectionCount(counted, 5000)).toMatchObject({ count: 1000 });
		expect(withConnectionCount(base, 3)).toEqual(base);
	});

	it('needs one connection or more to the same item', () => {
		const zero: Condition = { ...base, count: 0 };
		expect(withConnectionSame(zero, true)).toEqual({ ...base, count: 1, same: true });
		expect(withConnectionSame({ ...base, count: 2, same: true }, false)).toEqual({
			...base,
			count: 2
		});
		expect(withConnectionCount({ ...base, count: 2, same: true }, 0)).toMatchObject({ count: 1 });
		expect(withConnectionSame(base, true)).toEqual(base);
	});

	it('drops the count where it makes no sense', () => {
		const counted: Condition = { ...base, count: 2, same: true, direction: 'out' };
		expect(withConnectionMode(counted, 'none')).toEqual({
			kind: 'connection',
			mode: 'none',
			relationship: 'bought-from',
			direction: 'out'
		});
		expect(withConnectionMode(counted, 'to')).toEqual({
			...base,
			direction: 'out',
			mode: 'to',
			count: 2
		});
		expect(withConnectionDepth(counted, 3)).toEqual({
			...base,
			direction: 'out',
			depth: 3
		});
	});
});

describe('describing a counted connection', () => {
	it.each<[string, Condition, string]>([
		['at least', { ...base, count: 2 }, 'Has at least 2 connections'],
		['exactly one', { ...base, count: 1, count_op: 'eq' }, 'Has exactly 1 connection'],
		[
			'the same item',
			{ ...base, count: 2, count_op: 'lte', same: true },
			'Has at most 2 connections to the same item'
		],
		[
			'one item',
			{ ...base, mode: 'to', item: ITEM, count: 2 },
			'Has at least 2 connections to the shop'
		]
	])('says %s', (_name, c, text) => {
		expect(describeCondition(c, lookup)).toContain(text);
	});
});
