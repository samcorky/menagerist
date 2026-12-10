import { describe, expect, it } from 'vitest';
import type { EnrichmentProviderResponse, LookupRecordResponse } from '$lib/api/client';
import {
	AUTO_SEARCH_DELAY_MS,
	appendRecords,
	chosenKind,
	everyKind,
	kindGroups,
	searchesAsTyped,
	seeAllLabel,
	sourcesQuery
} from '$lib/sources-view';

const provider = (key: string, label: string, kinds: [string, string][]) =>
	({
		key,
		label,
		needs_api_key: false,
		attribution: null,
		website: null,
		kinds: kinds.map(([k, l]) => ({ key: k, label: l }))
	}) as EnrichmentProviderResponse;

const providers = [
	provider('tmdb', 'TMDB', [
		['movie', 'Films'],
		['person', 'People']
	]),
	provider('open_library', 'Open Library', [['book', 'Books']])
];

const record = (id: string) =>
	({
		external_id: id,
		title: id,
		details: [],
		image_url: null,
		url: null,
		item_ids: [],
		edition_item_ids: []
	}) as LookupRecordResponse;

describe('the kind in the address', () => {
	it('reads a kind a turned-on source has', () => {
		expect(chosenKind('tmdb:movie', providers)).toEqual({
			key: 'tmdb:movie',
			provider: 'tmdb',
			kind: 'movie',
			label: 'Films',
			source: 'TMDB'
		});
	});

	it.each([null, '', 'tmdb', 'tmdb:book', 'musicbrainz:album', ':movie'])(
		'treats %j as every kind',
		(value) => {
			expect(chosenKind(value, providers)).toBeNull();
		}
	);
});

describe('the kinds to choose from', () => {
	it('groups every kind under its source', () => {
		expect(kindGroups(providers)).toEqual([
			{
				source: 'TMDB',
				kinds: [
					{ key: 'tmdb:movie', label: 'Films' },
					{ key: 'tmdb:person', label: 'People' }
				]
			},
			{ source: 'Open Library', kinds: [{ key: 'open_library:book', label: 'Books' }] }
		]);
	});

	it('leaves the source unnamed when only one is on', () => {
		expect(kindGroups(providers.slice(0, 1)).map((group) => group.source)).toEqual([null]);
	});

	it('leaves out a source with no kinds', () => {
		expect(kindGroups([{ ...providers[0], kinds: [] }])).toEqual([]);
	});
});

describe('what is asked', () => {
	it('looks in every kind of every turned-on source', () => {
		expect([...everyKind(providers)]).toEqual(['tmdb:movie', 'tmdb:person', 'open_library:book']);
	});

	it('keeps the words and the kind in the address', () => {
		expect(sourcesQuery('dune  part two', null)).toBe('?q=dune++part+two');
		expect(sourcesQuery('dune', 'tmdb:movie')).toBe('?q=dune&kind=tmdb%3Amovie');
		expect(sourcesQuery('', null)).toBe('');
	});
});

describe('more of one kind', () => {
	it('adds the next page after the records already shown, once each', () => {
		const shown = [record('1'), record('2')];

		expect(appendRecords(shown, [record('2'), record('3')]).map((r) => r.external_id)).toEqual([
			'1',
			'2',
			'3'
		]);
	});

	it('names the kind and source a See all link opens', () => {
		expect(seeAllLabel({ kind_label: 'Films', provider_label: 'TMDB' })).toBe(
			'See all Films at TMDB'
		);
	});
});

describe('searching as the person types', () => {
	it('waits for a pause long enough not to ask on every key', () => {
		expect(AUTO_SEARCH_DELAY_MS).toBeGreaterThanOrEqual(500);
	});

	it.each([
		['star', '', true],
		['  star  ', 'star', false],
		['st', '', false],
		['   ', 'star', false],
		['star trek', 'star', true]
	])('typing %j over %j searches: %s', (draft, searched, expected) => {
		expect(searchesAsTyped(draft, searched)).toBe(expected);
	});
});
