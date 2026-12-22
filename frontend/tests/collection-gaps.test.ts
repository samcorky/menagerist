import { describe, expect, it } from 'vitest';
import { connectionLine, haveOf, missingLine } from '../src/lib/collection-gaps';

const gap = (over = {}) => ({
	have: 2,
	total: 6,
	at_least: false,
	missing: [{ title: 'Dune Messiah' }, { title: 'Children of Dune' }, { title: 'God Emperor' }],
	...over
});

describe('a gap in a collection', () => {
	it('says how many the person has of how many', () => {
		expect(haveOf(gap())).toBe('2 of 6');
		expect(haveOf(gap({ total: 20, at_least: true }))).toBe('2 of 20 or more');
	});

	it('names a few of the missing works and counts the rest', () => {
		expect(missingLine(gap())).toBe('Dune Messiah, Children of Dune, God Emperor and 1 more');
		expect(missingLine(gap({ total: 5, missing: gap().missing.slice(0, 3) }))).toBe(
			'Dune Messiah, Children of Dune, God Emperor'
		);
		expect(missingLine(gap({ total: 3, have: 2, missing: [{ title: 'Dune Messiah' }] }))).toBe(
			'Dune Messiah'
		);
	});
});

describe('a connection to make', () => {
	it('says how many of the people you have are not connected', () => {
		expect(connectionLine({ have: 2, total: 2, group_label: 'Cast' })).toBe(
			'2 people you have in cast not connected'
		);
		expect(connectionLine({ have: 1, total: 3, group_label: 'Cast' })).toBe(
			'1 of the 3 people you have in cast not connected'
		);
	});
});
