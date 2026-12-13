import { describe, expect, it } from 'vitest';
import {
	CHOSEN_SOURCES,
	conditionFor,
	EVERY_SOURCE,
	sourceChoice,
	withMediaMode,
	withSourceChoice
} from '$lib/query/builder';
import { describeCondition, type SummaryLookup } from '$lib/query/summary';
import type { Catalogue } from '$lib/query/fields';

const lookup = {
	typeLabel: (slug: string) => slug,
	fieldLabel: (_type: string, key: string) => key,
	sourceLabel: (key: string) => (key === 'musicbrainz' ? 'MusicBrainz' : null)
} as SummaryLookup;

describe('the linked source filter', () => {
	it('starts as linked to any source, and turns into each of the choices', () => {
		const start = conditionFor('source_link', {} as Catalogue);
		expect(start).toEqual({ kind: 'source_link', mode: 'has' });
		expect(sourceChoice(start as never)).toBe('');

		const none = withMediaMode(start, 'none');
		const chosen = withSourceChoice(none, 'musicbrainz');
		expect(chosen).toEqual({ kind: 'source_link', mode: 'none', in: ['musicbrainz'] });
		const every = withSourceChoice(chosen, EVERY_SOURCE);
		expect(every).toEqual({ kind: 'source_link', mode: 'none', every: true });
		expect(sourceChoice(every as never)).toBe(EVERY_SOURCE);
		expect(withSourceChoice(every, '')).toEqual(none);
	});

	it('keeps several sources chosen elsewhere', () => {
		const several = { kind: 'source_link', mode: 'has', in: ['a', 'b'] } as const;
		const row = { ...several, in: [...several.in] };
		expect(sourceChoice(row)).toBe(CHOSEN_SOURCES);
		expect(withSourceChoice(row, CHOSEN_SOURCES)).toBe(row);
	});

	it('says in words what it asks', () => {
		const say = (c: object) => describeCondition({ kind: 'source_link', ...c } as never, lookup);
		expect(say({ mode: 'has' })).toBe('Linked to a source');
		expect(say({ mode: 'none' })).toBe('Not linked to any source');
		expect(say({ mode: 'has', in: ['musicbrainz', 'other'] })).toBe(
			'Linked to MusicBrainz or other'
		);
		expect(say({ mode: 'none', in: ['musicbrainz'] })).toBe('Not linked to MusicBrainz');
		expect(say({ mode: 'has', every: true })).toBe('Linked to every source it can be');
		expect(say({ mode: 'none', every: true })).toBe('Missing a source its type uses');
	});
});
