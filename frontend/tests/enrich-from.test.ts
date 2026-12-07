import { describe, expect, it } from 'vitest';
import type { TypeSourceResponse } from '$lib/api/client';
import {
	addSource,
	availableProviders,
	kindChoices,
	moveSource,
	removeSource,
	rowsFromSources,
	setKind,
	showSection,
	sourcesChanged,
	sourcesRequest,
	type SourceRow
} from '$lib/enrich-from';

const films = {
	key: 'films',
	label: 'Film database',
	needs_api_key: true,
	attribution: null,
	website: null,
	pictures_saveable: false,
	kinds: [
		{ key: 'movie', label: 'Movies' },
		{ key: 'person', label: 'People' }
	]
};
const books = {
	key: 'books',
	label: 'Book database',
	needs_api_key: false,
	attribution: null,
	website: null,
	pictures_saveable: false,
	kinds: [{ key: 'book', label: 'Books' }]
};

const saved: TypeSourceResponse[] = [
	{
		provider: 'films',
		provider_label: 'Film database',
		kind: 'movie',
		kind_label: 'Movies',
		mapping: { released: 'year' },
		field_rank: {},
		enabled: true
	},
	{
		provider: 'gone',
		provider_label: 'gone',
		kind: 'x',
		kind_label: 'x',
		mapping: {},
		field_rank: {},
		enabled: false
	}
];

describe('rowsFromSources', () => {
	it('keeps what was chosen, the mapping included, and whether the source is on', () => {
		expect(rowsFromSources(saved)).toEqual([
			{
				provider: 'films',
				kind: 'movie',
				mapping: { released: 'year' },
				fieldRank: {},
				enabled: true
			},
			{ provider: 'gone', kind: 'x', mapping: {}, fieldRank: {}, enabled: false }
		]);
	});
});

describe('availableProviders', () => {
	it('offers only the sources that are on and not already chosen', () => {
		const rows = rowsFromSources([saved[0]]);
		expect(availableProviders([films, books], rows).map((p) => p.key)).toEqual(['books']);
	});
});

describe('addSource', () => {
	it('starts on the first kind the source searches', () => {
		expect(addSource([], films)).toEqual([
			{ provider: 'films', kind: 'movie', mapping: {}, fieldRank: {}, enabled: true }
		]);
	});

	it('does not add a source twice', () => {
		const once = addSource([], films);
		expect(addSource(once, films)).toEqual(once);
	});
});

describe('setKind and removeSource', () => {
	const rows: SourceRow[] = [
		{
			provider: 'films',
			kind: 'movie',
			mapping: { released: 'year' },
			fieldRank: {},
			enabled: true
		},
		{ provider: 'books', kind: 'book', mapping: {}, fieldRank: {}, enabled: true }
	];

	it('changes the kind of one source and leaves the rest', () => {
		const next = setKind(rows, 'films', 'person');
		expect(next[0].kind).toBe('person');
		expect(next[1]).toEqual(rows[1]);
	});

	it('removes one source', () => {
		expect(removeSource(rows, 'films').map((r) => r.provider)).toEqual(['books']);
	});
});

describe('moveSource', () => {
	const rows: SourceRow[] = ['a', 'b', 'c'].map((provider) => ({
		provider,
		kind: 'x',
		mapping: {},
		fieldRank: {},
		enabled: true
	}));
	const order = (list: SourceRow[]) => list.map((r) => r.provider).join('');

	it('moves a source earlier or later by one place', () => {
		expect(order(moveSource(rows, 'b', -1))).toBe('bac');
		expect(order(moveSource(rows, 'b', 1))).toBe('acb');
	});

	it('leaves the first and last where they are when moved past the ends', () => {
		expect(moveSource(rows, 'a', -1)).toBe(rows);
		expect(moveSource(rows, 'c', 1)).toBe(rows);
	});

	it('ignores a source that is not chosen, and does not change the list it was given', () => {
		expect(moveSource(rows, 'z', 1)).toBe(rows);
		moveSource(rows, 'a', 1);
		expect(order(rows)).toBe('abc');
	});

	it('is the order the request carries', () => {
		expect(sourcesRequest(moveSource(rows, 'c', -1)).sources.map((s) => s.provider)).toEqual([
			'a',
			'c',
			'b'
		]);
	});
});

describe('kindChoices', () => {
	it('lists the kinds of a source, and keeps a kind it no longer offers so it is not lost', () => {
		expect(kindChoices(films, 'movie').map((k) => k.key)).toEqual(['movie', 'person']);
		expect(kindChoices(films, 'retired').map((k) => k.key)).toEqual(['movie', 'person', 'retired']);
		expect(kindChoices(undefined, 'x').map((k) => k.key)).toEqual(['x']);
	});
});

describe('sourcesChanged', () => {
	it('is false for the same choices and true for any difference', () => {
		const rows = rowsFromSources(saved);
		expect(sourcesChanged(rows, rowsFromSources(saved))).toBe(false);
		expect(sourcesChanged(rows, removeSource(rows, 'gone'))).toBe(true);
		expect(sourcesChanged(rows, setKind(rows, 'films', 'person'))).toBe(true);
	});
});

describe('sourcesRequest', () => {
	it('sends every source, keeping the mapping', () => {
		expect(sourcesRequest(rowsFromSources([saved[0]]))).toEqual({
			sources: [{ provider: 'films', kind: 'movie', mapping: { released: 'year' }, field_rank: {} }]
		});
	});

	it('sends an empty list to clear', () => {
		expect(sourcesRequest([])).toEqual({ sources: [] });
	});
});

describe('showSection', () => {
	it('shows nothing for a type with no source when no source is on', () => {
		expect(showSection([], [])).toBe(false);
	});

	it('shows the section when a source is on, or one is already chosen', () => {
		expect(showSection([films], [])).toBe(true);
		expect(showSection([], rowsFromSources([saved[1]]))).toBe(true);
	});
});
