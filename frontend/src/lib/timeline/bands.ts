/**
 * Lanes laid along time, a band each: where each band's dates fall at a zoom.
 *
 * Counts arrive by month (a date that says only its year under the year). Close dates
 * are counted together in a dot for their decade, year or month, whichever the zoom
 * leaves room to tell apart; a dot's period is one the timeline can go to.
 */

export type BandScale = 'decade' | 'year' | 'month';

export interface Dot {
	/** `1980s`, `1984` or `1984-03`, as the timeline's period is written. */
	period: string;
	count: number;
	/** Where it is, in years: its period's middle. */
	at: number;
	/**
	 * By month, a year some of whose dates say only the year: every date of that year, as
	 * going to the year shows them, drawn apart from its months.
	 */
	whole: boolean;
}

/** At least this far apart, in pixels, for dots to be told apart. */
const ROOM = 24;
/** Ticks on the axis are at least this far apart, in pixels. */
const TICK_ROOM = 64;
const STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];

/** The longest period that a zoom of `perYear` pixels to a year has room to tell apart. */
export function scaleFor(perYear: number): BandScale {
	if (perYear / 12 >= ROOM) return 'month';
	if (perYear >= ROOM) return 'year';
	return 'decade';
}

/** The period a count by month is counted under, at `scale`. */
export function periodAt(start: string, scale: BandScale): string {
	if (scale === 'decade') return `${start.slice(0, 3)}0s`;
	if (scale === 'year') return start.slice(0, 4);
	return start;
}

/** The middle of a period, in years. */
export function middleOf(period: string): number {
	const year = Number(period.slice(0, 4));
	if (period.endsWith('s')) return year + 5;
	if (period.length === 4) return year + 0.5;
	return year + (Number(period.slice(5, 7)) - 0.5) / 12;
}

/** A band's dots at `scale`, the earliest first. */
export function dotsOf(
	periods: readonly { start: string; count: number }[],
	scale: BandScale
): Dot[] {
	const counted = new Map<string, number>();
	const byYear = new Map<string, number>();
	for (const { start, count } of periods) {
		const period = periodAt(start, scale);
		counted.set(period, (counted.get(period) ?? 0) + count);
		byYear.set(start.slice(0, 4), (byYear.get(start.slice(0, 4)) ?? 0) + count);
	}
	return [...counted]
		.map(([period, count]) => {
			const whole = scale === 'month' && period.length === 4;
			return {
				period,
				count: whole ? (byYear.get(period) ?? count) : count,
				at: middleOf(period),
				whole
			};
		})
		.sort((a, b) => a.at - b.at);
}

/** From the start of the first decade with a date to the end of the last, in years. */
export function spanOfBands(
	bands: readonly { periods: readonly { start: string }[] }[]
): { from: number; to: number } | null {
	const years = bands.flatMap((band) => band.periods.map((p) => Number(p.start.slice(0, 4))));
	if (!years.length) return null;
	return {
		from: Math.floor(Math.min(...years) / 10) * 10,
		to: Math.floor(Math.max(...years) / 10) * 10 + 10
	};
}

/**
 * The years marked on the axis: round ones, with room between them, and none closer than
 * the dots' decades, so that a decade's dot is not read as the year it sits on.
 */
export function ticksOf(from: number, to: number, perYear: number, scale: BandScale): number[] {
	const least = scale === 'decade' ? 10 : 1;
	const step =
		STEPS.find((each) => each >= least && each * perYear >= TICK_ROOM) ?? STEPS[STEPS.length - 1];
	const ticks: number[] = [];
	for (let year = Math.ceil(from / step) * step; year <= to; year += step) ticks.push(year);
	return ticks;
}
