import { describe, expect, it } from 'vitest';
import { clearedMessage, providerOfGroup } from '$lib/source-cache';

describe('providerOfGroup', () => {
	it('names the source a settings group belongs to', () => {
		expect(providerOfGroup('enrichment_tmdb')).toBe('tmdb');
		expect(providerOfGroup('enrichment_open_library')).toBe('open_library');
	});

	it('is null for any other group, and for the source prefix alone', () => {
		expect(providerOfGroup('media')).toBeNull();
		expect(providerOfGroup('enrichment_')).toBeNull();
		expect(providerOfGroup('enrichment')).toBeNull();
	});
});

describe('clearedMessage', () => {
	it('says how many cached lookups went, from which source', () => {
		expect(clearedMessage(42, 1, 'TMDB')).toBe('Cleared 42 cached lookups from TMDB');
		expect(clearedMessage(1, 1, 'TMDB')).toBe('Cleared 1 cached lookup from TMDB');
	});

	it('says so when there was nothing to clear', () => {
		expect(clearedMessage(0, 1, 'TMDB')).toBe('TMDB had nothing cached');
	});

	it('speaks of every source when more than one was cleared', () => {
		expect(clearedMessage(1200, 3, null)).toBe('Cleared 1,200 cached lookups from every source');
		expect(clearedMessage(0, 3, null)).toBe('No source had anything cached');
	});
});
