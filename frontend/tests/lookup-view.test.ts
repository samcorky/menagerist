import { describe, expect, it } from 'vitest';
import type { LookupGroupResponse, LookupRecordResponse } from '$lib/api/client';
import {
	groupHeading,
	groupNote,
	kindKey,
	lookOnly,
	orderedGroups,
	recordAction,
	requestBody
} from '$lib/lookup-view';

const record = (id: string, items: string[] = []) =>
	({
		external_id: id,
		title: id,
		details: [],
		image_url: null,
		url: null,
		item_ids: items,
		edition_item_ids: []
	}) as LookupRecordResponse;

const group = (
	providerKey: string,
	kind: string,
	records: LookupRecordResponse[] = [],
	types: string[] = [],
	failure: string | null = null
) =>
	({
		provider: providerKey,
		provider_label: providerKey === 'tmdb' ? 'TMDB' : 'Open Library',
		kind,
		kind_label: kind === 'movie' ? 'Films' : 'Books',
		type_ids: types,
		records,
		failure
	}) as LookupGroupResponse;

describe('requestBody', () => {
	it('names no kinds until the person chooses, so the server asks the types kinds', () => {
		expect(requestBody('star trek', null)).toEqual({ text: 'star trek' });
	});

	it('names the chosen kinds as source and kind pairs, even when none is chosen', () => {
		expect(requestBody('star trek', new Set(['tmdb:movie', 'open_library:book']))).toEqual({
			text: 'star trek',
			kinds: [
				{ provider: 'tmdb', kind: 'movie' },
				{ provider: 'open_library', kind: 'book' }
			]
		});
		expect(requestBody('x', new Set())).toEqual({ text: 'x', kinds: [] });
	});

	it('round-trips a source key that holds an underscore', () => {
		const [pair] = requestBody('x', new Set([kindKey('open_library', 'book')])).kinds ?? [];
		expect(pair).toEqual({ provider: 'open_library', kind: 'book' });
	});
});

describe('orderedGroups', () => {
	it('puts groups with records first and keeps the server order within each part', () => {
		const empty = group('tmdb', 'collection');
		const films = group('tmdb', 'movie', [record('1')]);
		const books = group('open_library', 'book', [record('2')]);
		expect(orderedGroups([empty, films, books])).toEqual([films, books, empty]);
	});
});

describe('recordAction', () => {
	it('opens an item that is already matched, the first when there are several', () => {
		expect(recordAction(group('tmdb', 'movie', [], ['t']), record('1', ['a', 'b']))).toEqual({
			kind: 'open',
			itemId: 'a'
		});
	});

	it('adds a record to the types that can take it, all of them for the person to choose', () => {
		expect(recordAction(group('tmdb', 'movie', [], ['t1', 't2']), record('1'))).toEqual({
			kind: 'add',
			typeIds: ['t1', 't2']
		});
	});

	it('offers nothing when no item is matched and no type can take it', () => {
		expect(recordAction(group('tmdb', 'collection'), record('1'))).toEqual({ kind: 'none' });
	});
});

describe('words for a group', () => {
	it('heads a group with the kind and the source', () => {
		expect(groupHeading(group('tmdb', 'movie'))).toBe('Films · TMDB');
	});

	it('says why a group has nothing', () => {
		expect(groupNote(group('tmdb', 'movie', [], [], 'TMDB could not be reached.'))).toBe(
			'TMDB could not be reached.'
		);
		expect(groupNote(group('tmdb', 'movie'))).toBe('Nothing found.');
		expect(groupNote(group('tmdb', 'movie', [record('1')]))).toBeNull();
	});

	it('knows a group that can only be looked at, because no type can take it', () => {
		expect(lookOnly(group('tmdb', 'collection', [record('1')]))).toBe(true);
		expect(lookOnly(group('tmdb', 'collection', [record('1')], ['t']))).toBe(false);
		expect(lookOnly(group('tmdb', 'collection'))).toBe(false);
	});
});
