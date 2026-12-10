import { describe, expect, it } from 'vitest';
import type {
	LookupGroupResponse,
	LookupRecordResponse,
	TypeSourceResponse
} from '$lib/api/client';
import {
	confidentMatch,
	kindsToAsk,
	matchDetail,
	matchesOf,
	textToAsk
} from '$lib/capture-matches';

const source = (provider: string, kind: string, enabled = true) =>
	({ provider, kind, enabled }) as TypeSourceResponse;

const record = (id: string, details: string[] = []) =>
	({ external_id: id, title: `Book ${id}`, details }) as LookupRecordResponse;

const group = (provider: string, records: LookupRecordResponse[]) =>
	({
		provider,
		provider_label: provider.toUpperCase(),
		kind: 'book',
		records
	}) as LookupGroupResponse;

describe('the kinds asked for a scan', () => {
	it('are those of the turned-on sources the type uses, once each', () => {
		expect(
			kindsToAsk([
				source('open_library', 'book'),
				source('tmdb', 'movie', false),
				source('open_library', 'book')
			])
		).toEqual([{ provider: 'open_library', kind: 'book' }]);
	});

	it('are none when the type has no source on', () => {
		expect(kindsToAsk([source('tmdb', 'movie', false)])).toEqual([]);
	});
});

describe('the matches of a scan', () => {
	it('are every record of every group, with where each came from', () => {
		const found = matchesOf(
			[group('a', [record('1'), record('2')]), group('b', [record('3')])],
			't'
		);

		expect(found.map((m) => [m.provider, m.record.external_id])).toEqual([
			['a', '1'],
			['a', '2'],
			['b', '3']
		]);
		expect(found[0].providerLabel).toBe('A');
	});

	it('leave out a group that gave nothing', () => {
		expect(matchesOf([group('a', [])], 't')).toEqual([]);
	});

	it('are confident only when the code names exactly one record', () => {
		const one = matchesOf([group('a', [record('1')])], 't');
		const two = matchesOf([group('a', [record('1'), record('2')])], 't');

		expect(confidentMatch(one)).toBe(one[0]);
		expect(confidentMatch(two)).toBeNull();
		expect(confidentMatch([])).toBeNull();
	});

	it('tell editions apart by their first two lines', () => {
		const [match] = matchesOf([group('a', [record('1', ['2012', 'Houghton', 'ISBN 1'])])], 't');

		expect(matchDetail(match)).toBe('2012 · Houghton');
	});
});

describe('matches with no type chosen', () => {
	const typed = (typeIds: string[], ...records: LookupRecordResponse[]) => ({
		...group('open_library', records),
		type_ids: typeIds
	});

	it('are only those some type can take, and carry the types', () => {
		const found = matchesOf([typed([], record('a')), typed(['t1'], record('b'))]);

		expect(found.map((m) => [m.record.external_id, m.typeIds])).toEqual([['b', ['t1']]]);
	});

	it('are cut to a short list', () => {
		const many = Array.from({ length: 9 }, (_, i) => record(`${i}`));

		expect(matchesOf([typed(['t1'], ...many)])).toHaveLength(5);
	});
});

describe('textToAsk', () => {
	it('is the code, else the name once it has three letters', () => {
		expect(textToAsk('978', 'x')).toBe('978');
		expect(textToAsk(null, ' Dune ')).toBe('Dune');
		expect(textToAsk(null, 'Du')).toBeNull();
	});
});
