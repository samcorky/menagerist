import { describe, expect, it } from 'vitest';
import { chosenFromSetting, settingFromChosen } from '$lib/home-totals';

describe('chosenFromSetting', () => {
	it('reads automatic, and anything that is not the setting’s shape, as automatic', () => {
		expect(chosenFromSetting({ automatic: true, measures: [] })).toBeNull();
		expect(chosenFromSetting(undefined)).toBeNull();
		expect(chosenFromSetting(['sum:film/price'])).toBeNull();
		expect(chosenFromSetting({ automatic: false, measures: 'sum' })).toBeNull();
	});

	it('reads the person’s own list, an empty one as none', () => {
		expect(chosenFromSetting({ automatic: false, measures: [] })).toEqual([]);
	});

	it('drops the null keys the server returns and anything that is not a total', () => {
		expect(
			chosenFromSetting({
				automatic: false,
				measures: [
					{ fn: 'sum', type: 'film', key: 'price', origin: null },
					{ fn: 'avg', type: null, key: null, origin: 'p1' },
					{ fn: 'count', type: null, key: null, origin: null, by: 'tag' },
					{ fn: 'count', by: 'field' },
					{ fn: 'total' },
					'sum',
					null
				]
			})
		).toEqual([
			{ fn: 'sum', type: 'film', key: 'price' },
			{ fn: 'avg', origin: 'p1' },
			{ fn: 'count', by: 'tag' },
			{ fn: 'count' }
		]);
	});
});

describe('settingFromChosen', () => {
	it('saves automatic, and the person’s own list as it is', () => {
		expect(settingFromChosen(null)).toEqual({ automatic: true, measures: [] });
		expect(settingFromChosen([])).toEqual({ automatic: false, measures: [] });
		expect(settingFromChosen([{ fn: 'sum', type: 'film', key: 'price' }])).toEqual({
			automatic: false,
			measures: [{ fn: 'sum', type: 'film', key: 'price' }]
		});
	});
});
