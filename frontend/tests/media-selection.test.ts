import { describe, expect, it } from 'vitest';
import { deleteOutcome, deleteQuestion, filesOpenFrom, selectionLabel } from '$lib/media-selection';

describe('selectionLabel', () => {
	it('says how many are picked, or invites picking', () => {
		expect(selectionLabel(0)).toBe('Select files');
		expect(selectionLabel(1)).toBe('1 selected');
		expect(selectionLabel(4)).toBe('4 selected');
	});
});

describe('deleteQuestion', () => {
	it('names the count, singular or plural', () => {
		expect(deleteQuestion(1)).toBe('Delete 1 file?');
		expect(deleteQuestion(5)).toBe('Delete 5 files?');
	});
});

describe('deleteOutcome', () => {
	it('says what was deleted, and when some could not be', () => {
		expect(deleteOutcome(1, 0)).toEqual({ ok: true, text: 'Deleted 1 file' });
		expect(deleteOutcome(3, 0)).toEqual({ ok: true, text: 'Deleted 3 files' });
		expect(deleteOutcome(3, 1)).toEqual({ ok: false, text: 'Deleted 2 of 3 files' });
		expect(deleteOutcome(2, 2)).toEqual({ ok: false, text: "Couldn't delete the files" });
	});
});

describe('filesOpenFrom', () => {
	it('is open unless the person closed it', () => {
		expect(filesOpenFrom(null)).toBe(true);
		expect(filesOpenFrom('open')).toBe(true);
		expect(filesOpenFrom('closed')).toBe(false);
		expect(filesOpenFrom('anything else')).toBe(true);
	});
});
