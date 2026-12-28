import { describe, expect, it } from 'vitest';
import type {
	CombinedReviewResponse,
	CombinedRowResponse,
	OfferedPictureResponse
} from '$lib/api/client';
import {
	appliedWords,
	applyComparisonBody,
	canPick,
	offerText,
	choicesFor,
	NO_PICTURES,
	pictureKey,
	outcomeWords,
	shownValue,
	sourceNote,
	splitRows,
	tickAllEmpty,
	tickedCount,
	tickedPictures,
	withCover,
	withPictureTick
} from '$lib/combined-review';

const row = (over: Partial<CombinedRowResponse> = {}): CombinedRowResponse => ({
	target: 'length',
	current: null,
	outcome: 'differ',
	offers: [
		{ provider: 'wiki', source_field: 'duration', value: 136 },
		{ provider: 'films', source_field: 'runtime', value: 150 }
	],
	proposed: 136,
	chosen_from: ['wiki'],
	status: 'new',
	ticked: true,
	combined: false,
	default_pick: 'wiki',
	...over
});

const list = (over: Partial<CombinedRowResponse> = {}) =>
	row({
		target: 'aka',
		outcome: 'merged',
		combined: true,
		proposed: ['One', 'Two'],
		chosen_from: ['wiki', 'films'],
		default_pick: null,
		...over
	});

const review = (rows: CombinedRowResponse[]): CombinedReviewResponse => ({
	rows,
	unmapped: [],
	placed: [],
	sources: [],
	version: '2026-12-05T12:00:00Z',
	fields: { length: 'Length', aka: 'Also known as' },
	own_fields: [],
	taken_keys: ['aka', 'length'],
	choice_offers: [],
	pictures: [],
	has_cover: false
});

const labels = { wiki: 'Wikidata', films: 'TMDB' };
const none = { ticks: {}, picks: {} };

describe('choicesFor', () => {
	it('takes the server ticks and the source the proposed value comes from', () => {
		const choices = choicesFor(review([row(), list()]), new Set(), none);

		expect(choices).toEqual({
			ticks: { length: true, aka: true },
			picks: { length: 'wiki', aka: null }
		});
	});

	it('keeps what the person ticked and picked across a re-read', () => {
		const before = { ticks: { length: false }, picks: { length: 'films' } };

		const choices = choicesFor(review([row()]), new Set(['length']), before);

		expect(choices).toEqual({ ticks: { length: false }, picks: { length: 'films' } });
	});

	it('drops a pick whose source no longer offers the field', () => {
		const before = { ticks: { length: true }, picks: { length: 'gone' } };

		expect(choicesFor(review([row()]), new Set(['length']), before).picks.length).toBe('wiki');
	});
});

describe('shownValue', () => {
	it('is the value of the source picked', () => {
		expect(shownValue(row(), 'films')).toBe(150);
	});

	it('is the merged list when no source is picked', () => {
		expect(shownValue(list(), null)).toEqual(['One', 'Two']);
	});
});

describe('applyComparisonBody', () => {
	it('names the picked source for a value and none for a list', () => {
		const found = review([row(), list(), row({ target: 'year', ticked: false })]);
		const choices = {
			ticks: { length: true, aka: true, year: false },
			picks: { length: 'films', aka: null, year: 'wiki' }
		};

		expect(applyComparisonBody(found, choices, { records: { films: 'm1' } }, {})).toEqual({
			version: '2026-12-05T12:00:00Z',
			fields: [{ target: 'length', provider: 'films' }, { target: 'aka' }],
			records: { films: 'm1' },
			mappings: {}
		});
		expect(tickedCount(found, choices.ticks)).toBe(2);
	});
});

describe('splitRows', () => {
	it('sets aside the fields the item already has', () => {
		const same = row({ target: 'aka', status: 'same', ticked: false });

		expect(splitRows([row(), same])).toEqual({ open: [row()], settled: [same] });
	});
});

describe('tickAllEmpty', () => {
	it('ticks every field the item has nothing in and leaves the rest', () => {
		const rows = [row(), row({ target: 'year', status: 'conflict' })];

		expect(tickAllEmpty(review(rows), { length: false, year: false })).toEqual({
			length: true,
			year: false
		});
	});
});

describe('words', () => {
	it('says how the sources stand', () => {
		expect(outcomeWords(row(), labels)).toBe('Sources differ');
		expect(outcomeWords(row({ outcome: 'agree' }), labels)).toBe('Sources agree');
		expect(outcomeWords(list(), labels)).toBe('Merged from Wikidata and TMDB');
		expect(outcomeWords(list({ chosen_from: [] }), labels)).toBe('Nothing to add');
		expect(
			outcomeWords(row({ outcome: 'only', offers: [row().offers[1]], chosen_from: [] }), labels)
		).toBe('Only TMDB');
	});

	it('says why a source takes no part, and nothing for one that was read', () => {
		const state = {
			provider: 'films',
			label: 'TMDB',
			kind: 'movie',
			status: 'read' as const,
			message: null,
			external_id: 'm1',
			linked: true,
			attribution: null,
			read_at: null
		};

		expect(sourceNote(state)).toBeNull();
		expect(sourceNote({ ...state, status: 'not_matched' })).toBe('TMDB: not linked to a record');
		expect(sourceNote({ ...state, status: 'off' })).toBe('TMDB: turned off');
		expect(sourceNote({ ...state, status: 'not_kept' })).toBe(
			'TMDB: its terms do not let values be kept'
		);
		expect(sourceNote({ ...state, status: 'unavailable', message: 'It did not answer.' })).toBe(
			'TMDB: It did not answer.'
		);
	});
});

describe('pictures', () => {
	const offered = (provider: string, saved = false): OfferedPictureResponse => ({
		provider,
		label: provider,
		ref: `${provider}-1`,
		image_url: `/api/v1/enrichment/sources/${provider}/images/${provider}-1`,
		saved
	});
	const withPictures = (hasCover: boolean) => ({
		...review([]),
		pictures: [offered('openlibrary'), offered('wiki')],
		has_cover: hasCover
	});
	const openlibrary = offered('openlibrary');
	const wiki = offered('wiki');

	it('names a picture by its source and reference', () => {
		expect(pictureKey(openlibrary)).toBe('openlibrary:openlibrary-1');
	});

	it('makes the first picture ticked the cover when the item has none', () => {
		const first = withPictureTick(withPictures(false), NO_PICTURES, openlibrary, true);
		expect(first).toEqual({
			ticks: { 'openlibrary:openlibrary-1': true },
			cover: 'openlibrary:openlibrary-1'
		});
		const second = withPictureTick(withPictures(false), first, wiki, true);
		expect(second.cover).toBe('openlibrary:openlibrary-1');
	});

	it('leaves the cover an item has alone unless the person picks one', () => {
		const ticked = withPictureTick(withPictures(true), NO_PICTURES, openlibrary, true);
		expect(ticked.cover).toBeNull();
		expect(withCover(ticked, pictureKey(openlibrary)).cover).toBe('openlibrary:openlibrary-1');
	});

	it('unticking the cover picture leaves no cover picked', () => {
		const ticked = withPictureTick(withPictures(false), NO_PICTURES, openlibrary, true);
		expect(withPictureTick(withPictures(false), ticked, openlibrary, false).cover).toBeNull();
	});

	it('lists the ticked pictures in the order offered', () => {
		const choices = {
			ticks: { 'wiki:wiki-1': true, 'openlibrary:openlibrary-1': true },
			cover: null
		};
		expect(tickedPictures(withPictures(false), choices).map((p) => p.provider)).toEqual([
			'openlibrary',
			'wiki'
		]);
	});

	it('sends the ticked pictures, the cover one marked, and nothing when none are ticked', () => {
		const choices = { ticks: { 'wiki:wiki-1': true }, cover: 'wiki:wiki-1' };
		const body = applyComparisonBody(withPictures(false), none, {}, {}, [], [], choices);
		expect(body.pictures).toEqual([{ provider: 'wiki', ref: 'wiki-1', as_cover: true }]);
		expect(applyComparisonBody(withPictures(false), none, {}, {})).not.toHaveProperty('pictures');
	});

	it('says what an apply did', () => {
		expect(appliedWords(1, 0)).toBe('Filled in 1 field');
		expect(appliedWords(3, 1)).toBe('Filled in 3 fields and kept 1 picture');
		expect(appliedWords(0, 2)).toBe('Kept 2 pictures');
	});
});

describe('choosing whose list to take', () => {
	it('keeps a source picked for a combined list, or combined itself', () => {
		const shown = review([list()]);
		const touched = new Set(['aka']);
		for (const picked of ['films', null]) {
			const before = { ticks: { aka: true }, picks: { aka: picked } };
			expect(choicesFor(shown, touched, before).picks.aka).toBe(picked);
		}
	});

	it('takes an uncombined list from the first source', () => {
		const tracks = list({
			outcome: 'differ',
			combined: false,
			default_pick: 'wiki',
			chosen_from: ['wiki']
		});
		const { picks } = choicesFor(review([tracks]), new Set(), { ticks: {}, picks: {} });
		expect(picks.aka).toBe('wiki');
	});

	it('offers a choice only where there is one', () => {
		expect(canPick(row())).toBe(true);
		expect(canPick(row({ outcome: 'agree' }))).toBe(false);
		expect(canPick(list())).toBe(true);
		expect(canPick(list({ status: 'same' }))).toBe(false);
		expect(canPick(list({ offers: [row().offers[0]] }))).toBe(false);
	});

	it('names a list by its length', () => {
		expect(offerText(['a'], String)).toBe('1 entry');
		expect(offerText(['a', 'b'], String)).toBe('2 entries');
		expect(offerText(136, String)).toBe('136');
	});
});
