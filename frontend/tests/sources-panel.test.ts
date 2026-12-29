import { describe, expect, it } from 'vitest';
import type {
	CombinedReviewResponse,
	CombinedRowResponse,
	SourceStateResponse
} from '../src/lib/api/client';
import { valueText } from '../src/lib/review';
import {
	addBody,
	addFieldBody,
	agreementWords,
	hasSources,
	matchingWords,
	moreWords,
	newFacts,
	panelGroups,
	panelRows,
	sourceCard
} from '../src/lib/sources-panel';

const NOW = new Date('2026-12-28T12:00:00Z');

const source = (patch: Partial<SourceStateResponse> = {}): SourceStateResponse => ({
	provider: 'tmdb',
	label: 'TMDB',
	kind: 'movie',
	status: 'read',
	message: null,
	external_id: '603',
	linked: true,
	attribution: 'Data from TMDB',
	read_at: '2026-12-25T12:00:00Z',
	...patch
});

const row = (patch: Partial<CombinedRowResponse> = {}): CombinedRowResponse => ({
	target: 'year',
	current: null,
	outcome: 'agree',
	combined: false,
	offers: [
		{ provider: 'tmdb', source_field: 'release_date', value: '1999-03-31' },
		{ provider: 'wikidata', source_field: 'publication date', value: '1999-03-31' }
	],
	proposed: '1999-03-31',
	chosen_from: [],
	status: 'new',
	ticked: true,
	default_pick: null,
	...patch
});

const review = (patch: Partial<CombinedReviewResponse> = {}): CombinedReviewResponse => ({
	rows: [],
	unmapped: [],
	placed: [],
	sources: [source(), source({ provider: 'wikidata', label: 'Wikidata' })],
	version: '2026-12-28T11:00:00Z',
	fields: { year: 'Release date', title: 'Title', length: 'Running time' },
	own_fields: [],
	taken_keys: ['year', 'title', 'length'],
	choice_offers: [],
	pictures: [],
	has_cover: false,
	...patch
});

describe('source cards', () => {
	it('say how long ago a source was read, and can be refreshed', () => {
		const card = sourceCard(source(), NOW);

		expect(card.when).toBe('Read 3 days ago');
		expect(card.exact).not.toBeNull();
		expect(card.note).toBeNull();
		expect(card.refreshable).toBe(true);
	});

	it('say why nothing shows from a source', () => {
		expect(sourceCard(source({ status: 'not_yet_read', read_at: null }), NOW)).toMatchObject({
			when: null,
			note: 'Nothing kept from it yet. Refresh to read it.',
			refreshable: true
		});
		expect(sourceCard(source({ status: 'off', read_at: null }), NOW)).toMatchObject({
			note: 'Turned off.',
			refreshable: false
		});
		expect(sourceCard(source({ status: 'not_kept', read_at: null }), NOW).note).toMatch(/terms/);
		expect(sourceCard(source({ status: 'not_matched', read_at: null }), NOW).note).toBe(
			'Not linked to a record.'
		);
		expect(
			sourceCard(source({ status: 'unavailable', message: 'TMDB is busy.', read_at: null }), NOW)
				.note
		).toBe('TMDB is busy.');
		expect(sourceCard(source({ status: 'unavailable', read_at: null }), NOW).note).toBe(
			"Couldn't be read."
		);
	});
});

describe('fact rows', () => {
	it('show one value where the sources agree, and each where they differ', () => {
		const rows = panelRows(
			review({
				rows: [
					row(),
					row({
						target: 'length',
						outcome: 'differ',
						offers: [
							{ provider: 'tmdb', source_field: 'runtime', value: 136 },
							{ provider: 'wikidata', source_field: 'duration', value: 150 }
						]
					})
				]
			})
		);

		expect(rows[0]).toMatchObject({ label: 'Release date', action: 'add', replaces: false });
		expect(rows[0].values).toEqual([{ provider: 'tmdb', label: 'TMDB', text: '1999-03-31' }]);
		expect(agreementWords(rows[0])).toBe('TMDB and Wikidata agree');
		expect(rows[1]).toMatchObject({ action: 'choose', agreeing: null });
		expect(rows[1].values.map((value) => value.text)).toEqual(['136', '150']);
		expect(agreementWords(rows[1])).toBe('Sources differ');
	});

	it('put what the item already has last, and say a value would replace one', () => {
		const rows = panelRows(
			review({
				rows: [
					row({ target: 'title', status: 'same', current: 'The Matrix' }),
					row({ status: 'source_changed', current: '1998', offers: [row().offers[0]] })
				]
			})
		);

		expect(rows.map((found) => found.target)).toEqual(['year', 'title']);
		expect(rows[0].replaces).toBe(true);
		expect(agreementWords(rows[0])).toBe('TMDB');
		expect(agreementWords(rows[1])).toBe('Already on this item');
	});
});

describe('a list the sources merge', () => {
	it('shows the merged list, and adds it from no one source', () => {
		const merged = review({
			rows: [
				row({
					target: 'tags',
					current: ['a'],
					outcome: 'merged',
					combined: true,
					status: 'source_changed',
					offers: [
						{ provider: 'tmdb', source_field: 'keywords', value: ['b'] },
						{ provider: 'wikidata', source_field: 'genre', value: ['c'] }
					],
					proposed: ['a', 'b', 'c'],
					chosen_from: ['tmdb', 'wikidata']
				})
			]
		});
		const [tags] = panelRows(merged);

		expect(tags).toMatchObject({ action: 'add', merged: true, replaces: false });
		expect(tags.values.map((value) => value.text)).toEqual([valueText(['a', 'b', 'c'])]);
		expect(agreementWords(tags)).toBe('Merged from TMDB and Wikidata');
		expect(addBody(merged, 'tags', null).fields).toEqual([{ target: 'tags' }]);
	});
});

describe('adding', () => {
	it('adds one value from what was kept', () => {
		expect(addBody(review(), 'year', 'tmdb')).toEqual({
			version: '2026-12-28T11:00:00Z',
			fields: [{ target: 'year', provider: 'tmdb' }],
			kept: true
		});
	});

	it('adds a field for a value that goes nowhere yet', () => {
		const facts = newFacts(
			review({
				unmapped: [
					{
						provider: 'tmdb',
						source_field: 'budget',
						value: 63000000,
						target: null,
						options: [],
						new_kinds: ['number', 'text'],
						needs_lookup: false,
						basis: null
					},
					{
						provider: 'wikidata',
						source_field: 'filming location',
						value: 'Sydney',
						target: null,
						options: [],
						new_kinds: ['location'],
						needs_lookup: true,
						basis: null
					},
					{
						provider: 'tmdb',
						source_field: 'poster_path',
						value: '/x.jpg',
						target: null,
						options: [],
						new_kinds: [],
						needs_lookup: false,
						basis: null
					}
				]
			})
		);

		expect(facts).toHaveLength(1);
		expect(facts[0]).toMatchObject({ label: 'Budget', source: 'TMDB', kind: 'number' });
		const body = addFieldBody(review(), facts[0]);
		const key = body.new_fields?.[0].key ?? '';
		expect(body).toEqual({
			version: '2026-12-28T11:00:00Z',
			fields: [{ target: key, provider: 'tmdb' }],
			kept: true,
			mappings: { tmdb: { budget: key } },
			new_fields: [{ key, label: 'Budget', kind: 'number' }]
		});
		expect(['year', 'title', 'length']).not.toContain(key);
	});
});

describe('showing the panel', () => {
	it('shows for a type with a source that is on', () => {
		expect(hasSources(review())).toBe(true);
		expect(hasSources(review({ sources: [source({ status: 'off', read_at: null })] }))).toBe(false);
	});
});

describe('grouping', () => {
	const fact = (provider: string, source_field: string) => ({
		provider,
		source_field,
		value: 'x',
		target: null,
		options: [],
		new_kinds: ['text' as const],
		needs_lookup: false,
		basis: null
	});

	it('puts each row in the group a person acts on it in', () => {
		const groups = panelGroups(
			review({
				rows: [
					row({ target: 'year' }),
					row({ target: 'title', status: 'same', current: 'The Matrix' }),
					row({
						target: 'length',
						outcome: 'differ',
						offers: [
							{ provider: 'tmdb', source_field: 'runtime', value: 136 },
							{ provider: 'wikidata', source_field: 'duration', value: 138 }
						]
					})
				],
				unmapped: [fact('tmdb', 'budget'), fact('wikidata', 'genre'), fact('tmdb', 'tagline')]
			})
		);

		expect(groups.toAdd.map((r) => r.target)).toEqual(['year']);
		expect(groups.disagree.map((r) => r.target)).toEqual(['length']);
		expect(groups.matching.map((r) => r.target)).toEqual(['title']);
		expect(groups.newFields.map((g) => [g.source, g.facts.map((f) => f.sourceField)])).toEqual([
			['TMDB', ['budget', 'tagline']],
			['Wikidata', ['genre']]
		]);
	});

	it('says how many a collapsed group holds', () => {
		const groups = panelGroups(
			review({
				rows: [row({ target: 'title', status: 'same', current: 'The Matrix' })],
				unmapped: [fact('tmdb', 'budget'), fact('tmdb', 'tagline')]
			})
		);

		expect(moreWords(groups.newFields[0])).toBe('2 more from TMDB');
		expect(matchingWords(groups.matching)).toBe('Matches 1 of your fields');
	});
});
