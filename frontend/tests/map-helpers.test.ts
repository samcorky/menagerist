import { describe, expect, it } from 'vitest';
import { arrowStep, plainText, tidyPoint } from '$lib/field-types/location/map-helpers';

describe('plainText', () => {
	it('leaves no markup in a credit', () => {
		expect(plainText(`<img src=x onerror="a('b')"> & co`)).toBe(
			'&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt; &amp; co'
		);
	});
});

describe('tidyPoint', () => {
	it.each([
		[
			{ lat: 51.50722249, lon: -0.1275 },
			{ lat: 51.507222, lon: -0.1275 }
		],
		[
			{ lat: 95, lon: 190 },
			{ lat: 90, lon: -170 }
		],
		[
			{ lat: -95, lon: -190 },
			{ lat: -90, lon: 170 }
		],
		[
			{ lat: 0, lon: 180 },
			{ lat: 0, lon: 180 }
		]
	])('tidies %o', (point, expected) => {
		expect(tidyPoint(point)).toEqual(expected);
	});
});

describe('arrowStep', () => {
	it('moves further without Shift', () => {
		expect(arrowStep('ArrowUp', false)).toEqual([0, -10]);
		expect(arrowStep('ArrowDown', true)).toEqual([0, 1]);
		expect(arrowStep('ArrowLeft', false)).toEqual([-10, 0]);
		expect(arrowStep('ArrowRight', true)).toEqual([1, 0]);
		expect(arrowStep('Enter', false)).toBeNull();
	});
});
