import { describe, expect, it } from 'vitest';
import type { ReviewResponse, ReviewRowResponse } from '$lib/api/client';
import {
	acceptAllEmpty,
	applyBody,
	canApply,
	canUse,
	choicesFor,
	redirect,
	basisWords,
	rowStatusWords,
	sourceFieldName,
	statusWords,
	summary,
	valueText
} from '$lib/review';

const row = (over: Partial<ReviewRowResponse> = {}): ReviewRowResponse => ({
	source_field: 'title',
	value: 'The Matrix',
	target: 'name',
	converted: 'The Matrix',
	current: null,
	status: 'new',
	ticked: true,
	options: ['name', 'description'],
	new_kinds: ['text'],
	needs_lookup: false,
	basis: 'same_name',
	...over
});

const review = (rows: ReviewRowResponse[], over: Partial<ReviewResponse> = {}): ReviewResponse => ({
	rows,
	external_id: 'm1',
	kind: 'movie',
	linked: false,
	attribution: null,
	can_apply: true,
	version: '2026-11-30T12:00:00Z',
	fields: { name: 'Name', description: 'Description', year: 'Year' },
	own_fields: [],
	taken_keys: ['description', 'name', 'year'],
	choice_offers: [],
	...over
});

describe('choicesFor', () => {
	it('ticks what the review ticks and nothing that has no target', () => {
		const rows = [
			row(),
			row({ source_field: 'isbn', target: null, status: null, ticked: false }),
			row({ source_field: 'year', status: 'item_edited', ticked: false })
		];

		const choices = choicesFor(review(rows), new Set(), { ticks: {}, targets: {} });

		expect(choices.ticks).toEqual({ title: true, isbn: false, year: false });
	});

	it('keeps what the person ticked or unticked when the review is read again', () => {
		const rows = [row(), row({ source_field: 'year', target: 'year', status: 'new' })];
		const before = { ticks: { title: false, year: true }, targets: {} };

		const choices = choicesFor(review(rows), new Set(['title']), before);

		expect(choices.ticks).toEqual({ title: false, year: true });
	});

	it('does not keep a tick for a field that now has no target', () => {
		const rows = [row({ target: null, status: null, ticked: false })];
		const before = { ticks: { title: true }, targets: {} };

		expect(choicesFor(review(rows), new Set(['title']), before).ticks.title).toBe(false);
	});

	it('takes the targets the server settled on', () => {
		const rows = [row(), row({ source_field: 'isbn', target: null })];

		expect(choicesFor(review(rows), new Set(), { ticks: {}, targets: {} }).targets).toEqual({
			title: 'name'
		});
	});
});

describe('redirect', () => {
	it('records the field the person chose for a source field, keeping earlier choices', () => {
		const first = redirect({}, 'plot', 'description');

		expect(redirect(first, 'year', 'name')).toEqual({ plot: 'description', year: 'name' });
	});
});

describe('acceptAllEmpty', () => {
	it('ticks every field the item has nothing in and leaves the rest as they were', () => {
		const rows = [
			row({ source_field: 'a', status: 'new' }),
			row({ source_field: 'b', status: 'conflict', ticked: false }),
			row({ source_field: 'c', status: 'new', target: null }),
			row({ source_field: 'd', status: 'same', ticked: false })
		];
		const ticks = { a: false, b: false, c: false, d: true };

		expect(acceptAllEmpty(review(rows), ticks)).toEqual({
			a: true,
			b: false,
			c: false,
			d: true
		});
	});
});

describe('summary and canApply', () => {
	const rows = [row(), row({ source_field: 'year', target: 'year' })];

	it('counts the ticked fields', () => {
		expect(summary(review(rows), { title: true, year: true })).toBe(2);
		expect(summary(review(rows), { title: false, year: false })).toBe(0);
	});

	it('allows applying only with something ticked, and only where the source allows it', () => {
		expect(canApply(review(rows), { title: true, year: false })).toBe(true);
		expect(canApply(review(rows), { title: false, year: false })).toBe(false);
		expect(canApply(review(rows, { can_apply: false }), { title: true })).toBe(false);
	});
});

describe('applyBody', () => {
	const rows = [
		row(),
		row({ source_field: 'year', target: 'year', ticked: false }),
		row({ source_field: 'isbn', target: null, status: null, ticked: false })
	];

	it('sends the ticked fields with their targets and the version of the review', () => {
		const body = applyBody(review(rows), { title: true, year: false, isbn: false }, 'films');

		expect(body.provider).toBe('films');
		expect(body.external_id).toBe('m1');
		expect(body.version).toBe('2026-11-30T12:00:00Z');
		expect(body.fields).toEqual([{ source_field: 'title', target: 'name' }]);
	});

	it('also sends where every field goes, ticked or not, to be remembered', () => {
		const body = applyBody(review(rows), { title: true }, 'films');

		expect(body.mapping).toEqual({ title: 'name', year: 'year' });
	});
});

describe('statusWords', () => {
	it('says each status in plain words, never the internal name', () => {
		const said = (['new', 'same', 'source_changed', 'item_edited', 'conflict'] as const).map(
			(status) => statusWords(status)
		);

		expect(said).toEqual([
			'Nothing there yet',
			'Already the same',
			'The source has a newer value',
			'You changed this',
			'You and the source both changed this'
		]);
		expect(statusWords(null)).toBe('No field fits yet');
	});
});

describe('valueText', () => {
	it('shows each kind of value as text a person can read', () => {
		expect(valueText('Dune')).toBe('Dune');
		expect(valueText({ lat: 50.2632, lon: -5.051, label: 'Truro' })).toBe(
			'Truro (50.2632, -5.051)'
		);
		expect(valueText(412)).toBe('412');
		expect(valueText(['Frank Herbert', 'Brian Herbert'])).toBe('Frank Herbert, Brian Herbert');
		expect(valueText({ a: 1 })).toBe('{"a":1}');
		expect(valueText(true)).toBe('Yes');
		expect(valueText(false)).toBe('No');
	});

	it('shows nothing for nothing', () => {
		expect(valueText(null)).toBe('');
		expect(valueText(undefined)).toBe('');
		expect(valueText('')).toBe('');
		expect(valueText([])).toBe('');
	});
});

describe('sourceFieldName', () => {
	it('reads a source field name like a label', () => {
		expect(sourceFieldName('page_count')).toBe('Page count');
		expect(sourceFieldName('isbn_13')).toBe('Isbn 13');
		expect(sourceFieldName('title')).toBe('Title');
		expect(sourceFieldName('')).toBe('');
	});
});

describe('rowStatusWords', () => {
	it('says new tags are added to the ones the item has, since it may already have some', () => {
		expect(rowStatusWords(row({ target: 'tags', status: 'new', current: ['classic'] }))).toBe(
			'Adds to the tags'
		);
	});

	it('otherwise says the status as it is', () => {
		expect(rowStatusWords(row({ status: 'new' }))).toBe('Nothing there yet');
		expect(rowStatusWords(row({ target: 'tags', status: 'same' }))).toBe('Already the same');
		expect(rowStatusWords(row({ target: null, status: null }))).toBe('No field fits yet');
	});
});

describe('basisWords', () => {
	const fields = { written_by: 'Authors' };

	it('says nothing for the same name, which needs no explaining', () => {
		expect(basisWords(row({ basis: 'same_name' }), fields)).toBeNull();
	});

	it('names the field a similar name matched', () => {
		expect(basisWords(row({ target: 'written_by', basis: 'similar_name' }), fields)).toBe(
			'Similar name: Authors'
		);
	});

	it('says a kept choice is the one the person saved', () => {
		expect(basisWords(row({ basis: 'chosen' }), fields)).toBe('Your saved choice');
	});

	it('says nothing where the value goes nowhere', () => {
		expect(basisWords(row({ target: null, basis: null }), fields)).toBeNull();
	});
});

describe('rows as text', () => {
	it('reads each track as a line', () => {
		expect(
			valueText([
				{ position: 'A1', title: 'So What', duration: 536 },
				{ title: 'Untimed' },
				{ position: '3', title: 'Already text', duration: '3:27' }
			])
		).toBe('A1. So What (8:56)\nUntimed\n3. Already text (3:27)');
	});
});

describe('a place still to be looked up', () => {
	const pending = row({
		source_field: 'birth_place',
		value: { label: 'Chicago' },
		target: 'birthplace',
		converted: null,
		status: null,
		ticked: false,
		needs_lookup: true
	});

	it('has its field, and is neither ticked nor sent', () => {
		const found = review([pending]);
		// A tick left from when it was looked up counts for nothing.
		const touched = new Set(['birth_place']);
		const choices = choicesFor(found, touched, { ticks: { birth_place: true }, targets: {} });

		expect(choices).toEqual({
			ticks: { birth_place: false },
			targets: { birth_place: 'birthplace' }
		});
		expect(canUse(pending)).toBe(false);
		expect(summary(found, { birth_place: true })).toBe(0);
		const sent = applyBody(found, { birth_place: true }, 'tmdb');
		expect(sent.fields).toEqual([]);
		// Where it goes is still remembered.
		expect(sent.mapping).toEqual({ birth_place: 'birthplace' });
		expect(rowStatusWords(pending)).toBe('Find it on the map to use it');
	});
});
