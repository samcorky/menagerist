import { describe, expect, it } from 'vitest';
import type { EnrichmentProviderResponse } from '$lib/api/client';
import { creditsFor, productName } from '$lib/about';

const provider = (over: Partial<EnrichmentProviderResponse>): EnrichmentProviderResponse => ({
	key: 'films',
	label: 'Film database',
	needs_api_key: false,
	kinds: [],
	attribution: null,
	...over
});

describe('creditsFor', () => {
	it('credits a source that asks for it, with the words it gave', () => {
		const [credit] = creditsFor([provider({ attribution: 'Data from the film database.' })]);
		expect(credit).toEqual({
			key: 'films',
			label: 'Film database',
			notice: 'Data from the film database.',
			logo: null
		});
	});

	it('gives TMDB its logo, which its terms ask for, and no other source one', () => {
		const credits = creditsFor([
			provider({ key: 'tmdb', label: 'TMDB', attribution: 'T' }),
			provider({ key: 'films', attribution: 'F' })
		]);
		expect(credits[0].logo).toBeTruthy();
		expect(credits[1].logo).toBeNull();
	});

	it('leaves out a source that asks for no credit, and keeps the order of the rest', () => {
		const credits = creditsFor([
			provider({ key: 'a', attribution: 'A' }),
			provider({ key: 'b' }),
			provider({ key: 'c', attribution: 'C' })
		]);
		expect(credits.map((c) => c.key)).toEqual(['a', 'c']);
	});

	it('has nothing to show when no source is on', () => {
		expect(creditsFor([])).toEqual([]);
	});
});

describe('productName', () => {
	it('gives the package name capitals', () => {
		expect(productName('menagerist')).toBe('Menagerist');
	});

	it('reads a name made of several words, and leaves capitals already there', () => {
		expect(productName('my-collection_manager')).toBe('My Collection Manager');
		expect(productName('MenaGerist')).toBe('MenaGerist');
	});

	it('is empty for an empty name', () => {
		expect(productName('')).toBe('');
	});
});
