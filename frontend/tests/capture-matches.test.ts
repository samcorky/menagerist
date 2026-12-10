import { describe, expect, it } from 'vitest';
import type {
	LookupGroupResponse,
	LookupRecordResponse,
	TypeSourceResponse
} from '$lib/api/client';
import { confidentMatch, kindsToAsk, matchDetail, matchesOf } from '$lib/capture-matches';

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
		const found = matchesOf([group('a', [record('1'), record('2')]), group('b', [record('3')])]);

		expect(found.map((m) => [m.provider, m.record.external_id])).toEqual([
			['a', '1'],
			['a', '2'],
			['b', '3']
		]);
		expect(found[0].providerLabel).toBe('A');
	});

	it('leave out a group that gave nothing', () => {
		expect(matchesOf([group('a', [])])).toEqual([]);
	});

	it('are confident only when the code names exactly one record', () => {
		const one = matchesOf([group('a', [record('1')])]);
		const two = matchesOf([group('a', [record('1'), record('2')])]);

		expect(confidentMatch(one)).toBe(one[0]);
		expect(confidentMatch(two)).toBeNull();
		expect(confidentMatch([])).toBeNull();
	});

	it('tell editions apart by their first two lines', () => {
		const [match] = matchesOf([group('a', [record('1', ['2012', 'Houghton', 'ISBN 1'])])]);

		expect(matchDetail(match)).toBe('2012 · Houghton');
	});
});
