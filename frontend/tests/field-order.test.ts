import { describe, expect, it } from 'vitest';
import type { SourceRow } from '../src/lib/enrich-from';
import { sourcesRequest } from '../src/lib/enrich-from';
import { preferredFor, preferSource, sharedTargets, sourcesFor } from '../src/lib/field-order';

const row = (
	provider: string,
	mapping: Record<string, string>,
	fieldRank: Record<string, number> = {}
): SourceRow => ({ provider, kind: 'person', mapping, fieldRank, enabled: true });

const rows = [
	row('wikidata', { birth_date: 'born', aliases: 'aka' }),
	row('tmdb', { birthday: 'born', biography: 'bio' }),
	row('open_library', { name: 'name' })
];

describe('which fields have a choice of source', () => {
	it('lists the fields two sources or more send somewhere', () => {
		expect(sharedTargets(rows)).toEqual(['born']);
	});

	it('counts a field once for a source that sends two of its fields there', () => {
		expect(sharedTargets([row('a', { x: 'born', y: 'born' }), row('b', { z: 'name' })])).toEqual(
			[]
		);
	});

	it('names the sources that send to a field', () => {
		expect(sourcesFor(rows, 'born').map((r) => r.provider)).toEqual(['wikidata', 'tmdb']);
	});
});

describe('preferring a source for a field', () => {
	it('is the type order until one is chosen', () => {
		expect(preferredFor(rows, 'born')).toBe('');
	});

	it('puts the chosen source first for that field only', () => {
		const next = preferSource(rows, 'born', 'tmdb');
		expect(preferredFor(next, 'born')).toBe('tmdb');
		expect(next[1].fieldRank).toEqual({ born: 0 });
		expect(next[0].fieldRank).toEqual({});
		expect(rows[1].fieldRank).toEqual({});
	});

	it('moves the preference to another source', () => {
		const next = preferSource(preferSource(rows, 'born', 'tmdb'), 'born', 'wikidata');
		expect(preferredFor(next, 'born')).toBe('wikidata');
		expect(next[1].fieldRank).toEqual({});
	});

	it('keeps what a source is preferred for elsewhere', () => {
		const first = preferSource(rows, 'bio', 'tmdb');
		expect(preferSource(first, 'born', 'tmdb')[1].fieldRank).toEqual({ bio: 0, born: 0 });
	});

	it('returns to the type order with an empty choice', () => {
		const next = preferSource(preferSource(rows, 'born', 'tmdb'), 'born', '');
		expect(preferredFor(next, 'born')).toBe('');
	});
});

describe('saving the preference', () => {
	it('sends where each source goes first, leaving out fields the type lost', () => {
		const chosen = preferSource(rows, 'born', 'tmdb');
		const request = sourcesRequest(chosen, new Set(['born', 'bio']));
		expect(request.sources[1].field_rank).toEqual({ born: 0 });
		const lost = sourcesRequest(chosen, new Set(['bio']));
		expect(lost.sources[1].field_rank).toEqual({});
	});
});
