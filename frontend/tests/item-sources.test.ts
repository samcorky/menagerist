import { describe, expect, it } from 'vitest';
import type {
	CombinedReviewResponse,
	EnrichNowResponse,
	ItemSourceResponse,
	LookupRecordResponse
} from '$lib/api/client';
import {
	foundFor,
	actionsFor,
	canCombine,
	gaveFields,
	enrichLabel,
	linkedTo,
	sourceSteps,
	canSuggest,
	relatedLabel,
	enrichSummary,
	fieldsToUpdate,
	updateLine,
	inSentence,
	searchLabel,
	searchStart,
	withLink,
	withoutLink,
	wordsFor,
	recognised
} from '$lib/item-sources';
import { formatDay } from '$lib/format-date';

const source = (over: Partial<ItemSourceResponse> = {}): ItemSourceResponse => ({
	provider: 'films',
	provider_label: 'Film database',
	kind: 'movie',
	kind_label: 'Movies',
	link: null,
	attribution: null,
	gave: [],
	gave_keys: [],
	search_hint: null,
	...over
});

const link = {
	external_id: 'm1',
	kind: 'movie',
	fetched_at: '2026-11-30T12:00:00Z',
	applied_at: null
};

describe('wordsFor', () => {
	it('names what the person can do for a source that is not linked', () => {
		expect(wordsFor(source())).toEqual({
			status: 'Not linked to a record yet',
			action: 'Link to a record at Film database'
		});
	});

	it('says an item is linked, and offers to unlink it', () => {
		expect(wordsFor(source({ link }))).toEqual({
			status: `Linked to a record at Film database, fetched ${formatDay(link.fetched_at)}`,
			action: 'Unlink from Film database'
		});
	});

	it('says when its values were applied', () => {
		const applied = { ...link, applied_at: '2026-12-03T09:30:00Z' };
		expect(wordsFor(source({ link: applied })).status).toBe(
			`Applied from Film database on ${formatDay(applied.applied_at)}`
		);
	});
});

describe('canCombine', () => {
	it('needs matches at two sources', () => {
		const books = source({ provider: 'books', link });

		expect(canCombine([source({ link }), books])).toBe(true);
		expect(canCombine([source({ link }), source({ provider: 'books' })])).toBe(false);
		expect(canCombine([])).toBe(false);
	});
});

describe('canSuggest', () => {
	it('needs a link to go on and a source still without one', () => {
		const books = source({ provider: 'books' });
		expect(canSuggest([source({ link }), books])).toBe(true);
		expect(canSuggest([source(), books])).toBe(false);
		expect(canSuggest([source({ link }), { ...books, link }])).toBe(false);
		expect(canSuggest([])).toBe(false);
	});
});

describe('linkedTo', () => {
	it('is true only for a source with a link', () => {
		expect(linkedTo(source())).toBe(false);
		expect(linkedTo(source({ link }))).toBe(true);
	});
});

describe('withLink and withoutLink', () => {
	const sources = [source(), source({ provider: 'books', provider_label: 'Books', kind: 'book' })];

	it('records a new link on one source and leaves the others', () => {
		const next = withLink(sources, 'films', link);
		expect(next[0].link).toEqual(link);
		expect(next[1].link).toBeNull();
	});

	it('forgets a link on one source', () => {
		const linked = withLink(sources, 'films', link);
		expect(withoutLink(linked, 'films')[0].link).toBeNull();
	});
});

describe('searchStart', () => {
	it('starts the search from the item name, trimmed', () => {
		expect(searchStart('  Dune  ')).toBe('Dune');
	});

	it('starts empty for an item with no name worth searching', () => {
		expect(searchStart('   ')).toBe('');
	});
});

describe('actionsFor', () => {
	it('offers Enrich first, then Link, for an item that is not matched', () => {
		expect(actionsFor(source())).toEqual(['enrich', 'link']);
	});

	it('offers Enrich and Unlink for one that is matched', () => {
		expect(actionsFor(source({ link }))).toEqual(['enrich', 'related', 'unlink']);
	});
});

describe('enrichLabel', () => {
	it('names the action by the source, which is also its accessible name', () => {
		expect(enrichLabel(source())).toBe('Enrich from Film database');
	});
});

describe('inSentence', () => {
	it('keeps the capitals of an acronym and drops a plain one', () => {
		expect(['TV seasons', 'People'].map(inSentence)).toEqual(['TV seasons', 'people']);
	});
});

describe('searchLabel', () => {
	it('lowers the first letter of a kind of record, as a sentence does', () => {
		expect(searchLabel('Films')).toBe('Search films');
		expect(searchLabel('Film collections')).toBe('Search film collections');
	});

	it('keeps a name that starts with an acronym as it is', () => {
		expect(searchLabel('TV series')).toBe('Search TV series');
	});
});

describe('formatDay', () => {
	const prefs = { locale: 'en-GB', order: 'dmy', clock: '24h', zone: 'UTC' } as const;

	it('gives the day alone, with the month in words', () => {
		expect(formatDay('2026-12-03T23:30:00Z', prefs)).toBe('3 December 2026');
	});

	it('returns what it cannot read', () => {
		expect(formatDay('soon')).toBe('soon');
	});
});

describe('what a source gave', () => {
	const source = {
		provider: 'wikidata',
		provider_label: 'Wikidata',
		kind: 'person',
		kind_label: 'People',
		link: null,
		attribution: null,
		search_hint: null,
		gave: ['Born', 'Birthplace'],
		gave_keys: ['born', 'birthplace']
	};

	it('names the fields that still hold its values, each with the key to take it back by', () => {
		expect(gaveFields(source)).toEqual([
			{ key: 'born', name: 'Born' },
			{ key: 'birthplace', name: 'Birthplace' }
		]);
	});

	it('has none when none do, or no key for a name', () => {
		expect(gaveFields({ ...source, gave: [], gave_keys: [] })).toEqual([]);
		expect(gaveFields({ ...source, gave_keys: ['born'] })).toEqual([{ key: 'born', name: 'Born' }]);
	});

	it('goes with the link', () => {
		expect(withoutLink([source], 'wikidata')[0].gave).toEqual([]);
		expect(withoutLink([source], 'wikidata')[0].gave_keys).toEqual([]);
	});
});

describe('enrichSummary', () => {
	const result = (over: Partial<EnrichNowResponse> = {}): EnrichNowResponse => ({
		outcome: 'filled',
		linked: [],
		applied: ['born', 'died', 'place'],
		skipped: [],
		filled_by: { films: 3 },
		review: {},
		group_id: 'u',
		pictures: 0,
		...over
	});
	const sources = [
		source(),
		source({ provider: 'wiki', provider_label: 'Wikidata' }),
		source({ provider: 'books', provider_label: 'Open Library' })
	];

	it('says how many fields were filled and from which source', () => {
		expect(enrichSummary(result(), sources)).toEqual({
			title: 'Filled 3 fields from Film database',
			description: undefined
		});
		expect(enrichSummary(result({ applied: ['born'] }), sources).title).toBe(
			'Filled 1 field from Film database'
		);
	});

	it('lists the sources, the one that gave most first', () => {
		const both = result({ filled_by: { films: 1, wiki: 2 } });
		expect(enrichSummary(both, sources).title).toBe(
			'Filled 3 fields from Wikidata and Film database'
		);
		const three = result({ filled_by: { films: 1, wiki: 2, books: 3 } });
		expect(enrichSummary(three, sources).title).toBe(
			'Filled 3 fields from Open Library, Wikidata and Film database'
		);
	});

	it('names a source it no longer knows by its key', () => {
		expect(enrichSummary(result({ filled_by: { gone: 3 } }), sources).title).toBe(
			'Filled 3 fields from gone'
		);
	});

	it('says a picture was kept as the cover, alone or with fields', () => {
		expect(enrichSummary(result({ pictures: 1 }), sources).description).toBe(
			'A picture was kept as the cover.'
		);
		expect(enrichSummary(result({ applied: [], filled_by: {}, pictures: 1 }), sources)).toEqual({
			title: 'Kept a picture as the cover',
			description: undefined
		});
	});

	it('says what was left alone', () => {
		expect(enrichSummary(result({ skipped: ['name'] }), sources).description).toBe(
			'1 field differs and was left alone.'
		);
		expect(enrichSummary(result({ skipped: ['a', 'b'] }), sources).description).toBe(
			'2 fields differ and were left alone.'
		);
	});

	it('says when there was nothing to fill', () => {
		expect(
			enrichSummary(result({ outcome: 'nothing_to_fill', applied: [], group_id: null }), sources)
		).toEqual({ title: 'Nothing new to fill in', description: undefined });
	});

	it('says why a source gave nothing, even when others filled', () => {
		const reasons = { wiki: "Nothing from Wikidata fits this type's fields." };
		expect(enrichSummary(result({ review: reasons }), sources).description).toBe(reasons.wiki);
		expect(
			enrichSummary(
				result({ outcome: 'nothing_to_fill', applied: [], group_id: null, review: reasons }),
				sources
			).description
		).toBe(reasons.wiki);
	});

	it('says which sources it linked, even when there was nothing to fill', () => {
		const linked = result({
			outcome: 'nothing_to_fill',
			linked: ['films', 'wiki', 'books'],
			applied: [],
			group_id: null,
			skipped: ['name']
		});
		expect(enrichSummary(linked, sources)).toEqual({
			title: 'Linked to Film database, Wikidata and Open Library',
			description: 'Nothing new to fill in. 1 field differs and was left alone.'
		});
	});

	it('mentions the links beside what it filled', () => {
		expect(enrichSummary(result({ linked: ['wiki'] }), sources).description).toBe(
			'Linked to Wikidata.'
		);
	});

	it('says why no source was certain', () => {
		const none = result({
			outcome: 'needs_review',
			applied: [],
			filled_by: {},
			group_id: null,
			review: {
				films: 'No match at Film database yet.',
				wiki: 'Wikidata has no saved mapping yet.'
			}
		});
		expect(enrichSummary(none, sources)).toEqual({
			title: "Couldn't be sure of a match",
			description: 'No match at Film database yet. Wikidata has no saved mapping yet.'
		});
		expect(enrichSummary({ ...none, review: {} }, sources).description).toBeUndefined();
	});
});

describe('fieldsToUpdate', () => {
	const row = (status: string, ticked: boolean) => ({ status, ticked });
	const review = (...rows: { status: string; ticked: boolean }[]) =>
		({ rows }) as unknown as CombinedReviewResponse;

	it('counts the fields the review would fill in or bring up to date', () => {
		expect(
			fieldsToUpdate(
				review(
					row('new', true),
					row('source_changed', true),
					row('same', false),
					row('conflict', false)
				)
			)
		).toBe(2);
	});

	it('leaves out what the review would not tick', () => {
		expect(fieldsToUpdate(review(row('new', false)))).toBe(0);
	});
});

describe('updateLine', () => {
	it('says nothing when there is nothing to add', () => {
		expect(updateLine(0)).toBeNull();
	});

	it('counts the fields, one or more', () => {
		expect(updateLine(1)).toBe('Your sources have something to add to 1 field.');
		expect(updateLine(3)).toBe('Your sources have something to add to 3 fields.');
	});
});

describe('relatedLabel', () => {
	it('names the source whose linked records are offered', () => {
		expect(relatedLabel(source({ provider_label: 'TMDB' }))).toBe(
			'Connect what TMDB links to this'
		);
	});
});

describe('recognised', () => {
	const source = { provider_label: 'Open Library', website: 'https://openlibrary.org' };

	it('names a pasted ISBN, with or without hyphens', () => {
		expect(recognised('978-0-441-17271-9', source)).toBe('ISBN 9780441172719');
		expect(recognised('0441172717', source)).toBe('ISBN 0441172717');
		expect(recognised('043942089x', source)).toBe('ISBN 043942089x');
	});

	it('names another run of digits as a barcode', () => {
		expect(recognised('5000000000000', source)).toBe('barcode 5000000000000');
		expect(recognised('12345678', source)).toBe('barcode 12345678');
	});

	it("names an address at the source's own site, and no other", () => {
		expect(recognised('https://openlibrary.org/books/OL1M', source)).toBe(
			'a link from Open Library'
		);
		expect(recognised('https://www.openlibrary.org/works/OL1W', source)).toBe(
			'a link from Open Library'
		);
		expect(recognised('https://example.com/books/OL1M', source)).toBeNull();
		expect(recognised('https://openlibrary.org/x', { provider_label: 'X' })).toBeNull();
		expect(recognised('https://', source)).toBeNull();
	});

	it('says nothing of ordinary words or short numbers', () => {
		expect(recognised('Dune', source)).toBeNull();
		expect(recognised('1984', source)).toBeNull();
		expect(recognised('', source)).toBeNull();
	});
});

describe('sourceSteps', () => {
	const actions = (linked: boolean, combine: boolean, unlinked: boolean) =>
		sourceSteps({ linked, combine, unlinked }).map((step) => step.action);

	it('leads with looking for a match when nothing is linked', () => {
		expect(actions(false, false, true)).toEqual(['look', 'enrich']);
		expect(sourceSteps({ linked: false, combine: false, unlinked: true })[1].line).toMatch(
			/id the item holds/
		);
	});

	it('leads with Enrich once linked, then filling in and looking', () => {
		expect(actions(true, true, true)).toEqual(['enrich', 'fill', 'look']);
	});

	it('offers only what applies', () => {
		expect(actions(true, false, false)).toEqual(['enrich']);
		expect(actions(true, false, true)).toEqual(['enrich', 'look']);
	});

	it('says what each does', () => {
		expect(
			sourceSteps({ linked: true, combine: true, unlinked: true }).map((step) => step.line)
		).toEqual([
			'Fills empty fields from your linked sources',
			'Choose each field from every linked source',
			'Search your other sources by name'
		]);
	});
});

describe('foundFor', () => {
	const record = (item_ids: string[]): LookupRecordResponse => ({
		external_id: 'm1',
		title: 'The Matrix',
		details: [],
		image_url: null,
		url: null,
		item_ids,
		edition_item_ids: [],
		agrees: ''
	});

	it('counts the other items matched to each record, not the one being searched for', () => {
		const found = foundFor('mine', [record(['mine', 'copy']), record([])]);

		expect(found.map(({ otherItems }) => otherItems)).toEqual([1, 0]);
		expect(found[0].record.external_id).toBe('m1');
	});
});
