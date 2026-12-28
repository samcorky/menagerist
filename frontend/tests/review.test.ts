import { describe, expect, it } from 'vitest';
import { basisWords, sourceFieldName, statusWords, valueText } from '$lib/review';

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

describe('basisWords', () => {
	const fields = { written_by: 'Authors' };

	it('says why a field goes somewhere, but not for the same name', () => {
		expect(basisWords('written_by', 'similar_name', fields)).toBe('Similar name: Authors');
		expect(basisWords('minutes', 'chosen', fields)).toBe('Your saved choice');
		expect(basisWords('name', 'same_name', fields)).toBeNull();
		expect(basisWords(null, null, fields)).toBeNull();
	});
});
