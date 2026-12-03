import { describe, expect, it } from 'vitest';
import type { EnrichmentProviderResponse, LookupRecordResponse } from '$lib/api/client';
import {
	AUTO_SEARCH_DELAY_MS,
	appendRecords,
	chosenKind,
	everyKind,
	kindTabs,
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

describe('the kind tabs', () => {
	it('offers every kind after All, marking the chosen one', () => {
		const tabs = kindTabs(providers, 'tmdb:person');

		expect(tabs.map((tab) => [tab.key, tab.label, tab.current])).toEqual([
			[null, 'All', false],
			['tmdb:movie', 'Films', false],
			['tmdb:person', 'People', true],
			['open_library:book', 'Books', false]
		]);
	});

	it('marks All when no kind is chosen', () => {
		expect(kindTabs(providers, null)[0].current).toBe(true);
	});

	it('names the source beside each kind only when more than one source is on', () => {
		expect(kindTabs(providers, null).map((tab) => tab.source)).toEqual([
			null,
			'TMDB',
			'TMDB',
			'Open Library'
		]);
		expect(kindTabs(providers.slice(0, 1), null).map((tab) => tab.source)).toEqual([
			null,
			null,
			null
		]);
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
