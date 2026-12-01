import { describe, expect, it } from 'vitest';
import type { EnrichmentProviderResponse } from '$lib/api/client';
import { creditsFor } from '$lib/about';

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
			notice: 'Data from the film database.'
		});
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
