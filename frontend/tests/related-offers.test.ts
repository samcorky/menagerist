import { describe, expect, it } from 'vitest';
import type { LookupRecordResponse } from '$lib/api/client';
import { doneSummary, offersFor, startingTicks } from '$lib/related-offers';

const record = (id: string, items: string[]): LookupRecordResponse =>
	({
		external_id: id,
		title: id,
		details: [],
		image_url: null,
		url: null,
		item_ids: items,
		edition_item_ids: []
	}) as LookupRecordResponse;

describe('offersFor', () => {
	const offers = offersFor(
		[
			record('a', ['x']),
			record('b', []),
			record('c', ['y', 'z']),
			record('d', ['w']),
			record('e', ['me'])
		],
		'me',
		new Set(['w'])
	);

	it('says what can be done with each record', () => {
		expect(offers.map((offer) => [offer.record.external_id, offer.state])).toEqual([
			['a', 'yours'],
			['b', 'missing'],
			['c', 'unclear'],
			['d', 'connected'],
			['e', 'connected']
		]);
	});

	it('carries the item of a record that is exactly one', () => {
		expect(offers.map((offer) => offer.itemId)).toEqual(['x', null, null, 'w', 'me']);
	});
});

describe('startingTicks', () => {
	it('ticks the records that are yours and nothing to be created', () => {
		const offers = offersFor([record('a', ['x']), record('b', [])], 'me', new Set());
		expect([...startingTicks(offers)]).toEqual(['a']);
	});
});

describe('doneSummary', () => {
	it('counts what was connected, and what was made as well', () => {
		expect(doneSummary(1, 0)).toBe('Connected 1 record');
		expect(doneSummary(3, 0)).toBe('Connected 3 records');
		expect(doneSummary(2, 1)).toBe('Created 1 record and connected 2 records');
	});
});
