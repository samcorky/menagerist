import { describe, expect, it } from 'vitest';
import type {
	EnrichmentProviderResponse,
	LookupGroupResponse,
	LookupRecordResponse
} from '$lib/api/client';
import {
	askedKinds,
	groupHeading,
	groupNote,
	kindChips,
	kindKey,
	lookOnly,
	orderedGroups,
	recordAction,
	requestBody,
	toggled
} from '$lib/lookup-view';

const provider = (key: string, label: string, kinds: [string, string][]) =>
	({
		key,
		label,
		needs_api_key: false,
		attribution: null,
		website: null,
		kinds: kinds.map(([k, l]) => ({ key: k, label: l }))
	}) as EnrichmentProviderResponse;

const record = (id: string, items: string[] = []) =>
	({
		external_id: id,
		title: id,
		details: [],
		image_url: null,
		url: null,
		item_ids: items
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

const providers = [
	provider('tmdb', 'TMDB', [
		['movie', 'Films'],
		['collection', 'Film collections']
	]),
	provider('open_library', 'Open Library', [['book', 'Books']])
];

describe('kindChips', () => {
	it('has a chip for every kind of every turned-on source, in order', () => {
		expect(kindChips(providers, new Set()).map((c) => c.key)).toEqual([
			'tmdb:movie',
			'tmdb:collection',
			'open_library:book'
		]);
	});

	it('presses the kinds that were asked, and no others', () => {
		const chips = kindChips(providers, new Set(['tmdb:movie', 'open_library:book']));
		expect(chips.map((c) => [c.key, c.pressed])).toEqual([
			['tmdb:movie', true],
			['tmdb:collection', false],
			['open_library:book', true]
		]);
	});

	it('names each chip for its kind and its source', () => {
		const [films] = kindChips(providers, new Set());
		expect([films.label, films.source]).toEqual(['Films', 'TMDB']);
	});

	it('has none when no source is turned on', () => {
		expect(kindChips([], new Set())).toEqual([]);
	});
});

describe('askedKinds, toggled and requestBody', () => {
	it('reads which kinds were asked from the groups an answer holds', () => {
		const asked = askedKinds([group('tmdb', 'movie'), group('open_library', 'book')]);
		expect([...asked]).toEqual(['tmdb:movie', 'open_library:book']);
	});

	it('ticks a kind that is not asked and unticks one that is, leaving the set it was given', () => {
		const asked = new Set(['tmdb:movie']);
		expect([...toggled(asked, { key: 'tmdb:collection' })]).toEqual([
			'tmdb:movie',
			'tmdb:collection'
		]);
		expect([...toggled(asked, { key: 'tmdb:movie' })]).toEqual([]);
		expect([...asked]).toEqual(['tmdb:movie']);
	});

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
