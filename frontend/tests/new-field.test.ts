import { describe, expect, it } from 'vitest';
import { fieldName, newField, pointingElsewhere } from '$lib/new-field';
import { applyComparisonBody } from '$lib/combined-review';
import { applyBody } from '$lib/review';

const added = { key: 'written_by', label: 'Written by', kind: 'list' as const };

describe('newField', () => {
	it('takes its key from the name, clear of the keys already used', () => {
		expect(newField(' Written by ', 'list', ['name'])).toEqual(added);
		expect(newField('Written by', 'list', ['written_by']).key).toBe('written_by_2');
	});
});

describe('fieldName', () => {
	const fields = { pages: 'Pages', note: 'Note' };

	it('says which fields only this item has', () => {
		expect(fieldName('pages', fields, ['note'])).toBe('Pages');
		expect(fieldName('note', fields, ['note'])).toBe('Note (this item)');
		expect(fieldName('gone', fields, [])).toBe('gone');
	});
});

describe('pointingElsewhere', () => {
	it('drops the choices that sent something to a field', () => {
		const mappings = {
			wiki: { authors: 'written_by', pages: 'pages' },
			films: { a: 'written_by' }
		};

		expect(pointingElsewhere(mappings, 'written_by')).toEqual({
			wiki: { pages: 'pages' },
			films: {}
		});
	});
});

describe('applying', () => {
	const empty = { version: 'v', rows: [], pictures: [] };

	it('sends the new fields with a review of one source', () => {
		const review = { ...empty, external_id: 'm1' } as unknown as Parameters<typeof applyBody>[0];

		expect(applyBody(review, {}, 'films', [added]).new_fields).toEqual([added]);
		expect(applyBody(review, {}, 'films')).not.toHaveProperty('new_fields');
	});

	it('sends the new fields with a review of all sources', () => {
		const review = empty as unknown as Parameters<typeof applyComparisonBody>[0];
		const choices = { ticks: {}, picks: {} };

		expect(applyComparisonBody(review, choices, {}, {}, [added]).new_fields).toEqual([added]);
		expect(applyComparisonBody(review, choices, {}, {})).not.toHaveProperty('new_fields');
	});
});
