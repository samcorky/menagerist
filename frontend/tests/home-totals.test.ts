import { describe, expect, it } from 'vitest';
import {
	AUTOMATIC,
	chosenFromSetting,
	settingFromChosen,
	tokenToTotal,
	totalToToken
} from '$lib/home-totals';

describe('totalToToken and tokenToTotal', () => {
	it('round-trips a type field, a saved field and a count', () => {
		for (const total of [
			{ fn: 'sum' as const, type: 'film', key: 'price' },
			{ fn: 'avg' as const, origin: 'p1' },
			{ fn: 'count' as const }
		]) {
			expect(tokenToTotal(totalToToken(total))).toEqual(total);
		}
	});

	it('writes the strings the server keeps', () => {
		expect(totalToToken({ fn: 'sum', type: 'film', key: 'price' })).toBe('sum:film/price');
		expect(totalToToken({ fn: 'avg', origin: 'p1' })).toBe('avg:origin=p1');
	});

	it('keeps a key that has a slash in it', () => {
		expect(tokenToTotal('sum:film/a/b')).toEqual({ fn: 'sum', type: 'film', key: 'a/b' });
	});

	it('refuses what is not a total', () => {
		for (const token of ['total:film/price', 'sum', 'sum:film', 'sum:/price', 'sum:origin=', 'x']) {
			expect(tokenToTotal(token)).toBeNull();
		}
	});
});

describe('chosenFromSetting and settingFromChosen', () => {
	it('reads the automatic marker, or anything that is not a list, as automatic', () => {
		expect(chosenFromSetting([AUTOMATIC])).toBeNull();
		expect(chosenFromSetting(undefined)).toBeNull();
		expect(chosenFromSetting('sum:film/price')).toBeNull();
	});

	it('reads a list as the person’s own totals, an empty one as none', () => {
		expect(chosenFromSetting(['sum:film/price', 'bad', 3])).toEqual([
			{ fn: 'sum', type: 'film', key: 'price' }
		]);
		expect(chosenFromSetting([])).toEqual([]);
	});

	it('saves automatic as its marker and a list as strings', () => {
		expect(settingFromChosen(null)).toEqual([AUTOMATIC]);
		expect(settingFromChosen([])).toEqual([]);
		expect(settingFromChosen([{ fn: 'sum', type: 'film', key: 'price' }])).toEqual([
			'sum:film/price'
		]);
	});
});
