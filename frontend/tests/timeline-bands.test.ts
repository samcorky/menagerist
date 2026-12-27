import { describe, expect, it } from 'vitest';
import { dotsOf, middleOf, periodAt, scaleFor, spanOfBands, ticksOf } from '$lib/timeline/bands';
import { readLanes, laneParams, newLanes, readLayout } from '$lib/timeline/lanes';
import { readPeriod } from '$lib/timeline/words';

const MONTHS = [
	{ start: '1979', count: 1 },
	{ start: '1982-06', count: 2 },
	{ start: '1982-07', count: 1 },
	{ start: '1986', count: 1 },
	{ start: '2019-10', count: 3 }
];

describe('lanes along time', () => {
	it('count close dates together until zoomed in far enough to tell them apart', () => {
		expect([1, 10, 23].map(scaleFor)).toEqual(['decade', 'decade', 'decade']);
		expect([24, 100, 287].map(scaleFor)).toEqual(['year', 'year', 'year']);
		expect(scaleFor(288)).toBe('month');
		const at = (scale: 'decade' | 'year' | 'month') =>
			dotsOf(MONTHS, scale).map((dot) => [dot.period, dot.count]);
		expect(at('decade')).toEqual([
			['1970s', 1],
			['1980s', 4],
			['2010s', 3]
		]);
		expect(at('year')).toEqual([
			['1979', 1],
			['1982', 3],
			['1986', 1],
			['2019', 3]
		]);
		expect(at('month')).toEqual([
			['1979', 1],
			['1982-06', 2],
			['1982-07', 1],
			['1986', 1],
			['2019-10', 3]
		]);
		expect(dotsOf(MONTHS, 'year').some((dot) => dot.whole)).toBe(false);
	});

	it('by month, draw a year with dates of no month apart, counting all its dates', () => {
		const dots = dotsOf(
			[
				{ start: '1979', count: 1 },
				{ start: '1979-06', count: 2 },
				{ start: '1980-01', count: 1 }
			],
			'month'
		);
		expect(dots.map((dot) => [dot.period, dot.count, dot.whole])).toEqual([
			['1979-06', 2, false],
			['1979', 3, true],
			['1980-01', 1, false]
		]);
	});

	it('go to periods the timeline can show', () => {
		for (const scale of ['decade', 'year', 'month'] as const) {
			for (const { start } of MONTHS) {
				expect(readPeriod(periodAt(start, scale))).toBe(periodAt(start, scale));
			}
		}
	});

	it('mark each dot at the middle of its period', () => {
		expect(middleOf('1980s')).toBe(1985);
		expect(middleOf('1984')).toBe(1984.5);
		expect(middleOf('1984-01')).toBeCloseTo(1984 + 1 / 24);
		expect(middleOf('1984-12')).toBeCloseTo(1985 - 1 / 24);
	});

	it('span whole decades, with round years marked', () => {
		expect(spanOfBands([{ periods: MONTHS }, { periods: [] }])).toEqual({ from: 1970, to: 2020 });
		expect(spanOfBands([{ periods: [{ start: '2020-01' }] }])).toEqual({ from: 2020, to: 2030 });
		expect(spanOfBands([{ periods: [] }])).toBeNull();
		expect(ticksOf(1970, 2020, 10, 'decade')).toEqual([1970, 1980, 1990, 2000, 2010, 2020]);
		expect(ticksOf(1970, 2020, 14, 'decade')).toEqual([1970, 1980, 1990, 2000, 2010, 2020]);
		expect(ticksOf(1970, 2020, 4, 'decade')).toEqual([1980, 2000, 2020]);
		expect(ticksOf(1970, 2000, 30, 'year')).toEqual([1970, 1975, 1980, 1985, 1990, 1995, 2000]);
		expect(ticksOf(1970, 1975, 100, 'month')).toEqual([1970, 1971, 1972, 1973, 1974, 1975]);
		expect(ticksOf(0, 3000, 0.01, 'decade')).toEqual([0, 1000, 2000, 3000]);
	});

	it('are a layout the address keeps', () => {
		const lanes = { ...newLanes('tag'), layout: 'bands' as const };
		const params = new URLSearchParams(laneParams(lanes));
		expect(params.get('lane-layout')).toBe('bands');
		expect(readLanes(params)).toEqual(lanes);
		expect(['columns', 'bands', 'one', 'sideways', null].map(readLayout)).toEqual([
			'columns',
			'bands',
			'one',
			'columns',
			'columns'
		]);
	});
});
