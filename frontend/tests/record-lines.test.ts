import { describe, expect, it } from 'vitest';
import { recordLines } from '$lib/record-lines';

describe('recordLines', () => {
	it('puts short details on one line and keeps a long one on its own', () => {
		expect(
			recordLines([
				'1979',
				'132 minutes',
				'Robert Wise',
				'The crew of the Enterprise meet a vast cloud heading for Earth.'
			])
		).toEqual([
			'1979 · 132 minutes · Robert Wise',
			'The crew of the Enterprise meet a vast cloud heading for Earth.'
		]);
	});

	it('starts a new line after a long detail', () => {
		const long = 'A long description that is far too long to share a line with others.';
		expect(recordLines(['Frank Herbert', long, '1965', 'Chilton Books'])).toEqual([
			'Frank Herbert',
			long,
			'1965 · Chilton Books'
		]);
	});

	it('leaves out empty details', () => {
		expect(recordLines(['', '1965', '  '])).toEqual(['1965']);
	});

	it('gives no lines for no details', () => {
		expect(recordLines([])).toEqual([]);
	});
});
