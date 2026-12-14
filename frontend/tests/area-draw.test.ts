// An area drawn by hand: its corners as the outline that is saved.
import { describe, expect, it } from 'vitest';

import { outlineOf } from '$lib/field-types/location/area-draw';

const corners = [
	{ lat: 50, lon: -1 },
	{ lat: 50, lon: 0 },
	{ lat: 51, lon: 0 }
];

describe('outlineOf', () => {
	it('is one polygon of one ring, longitude first, ending where it began', () => {
		expect(outlineOf(corners)).toEqual([
			[
				[
					[-1, 50],
					[0, 50],
					[0, 51],
					[-1, 50]
				]
			]
		]);
	});

	it('is nothing until there are three corners', () => {
		expect(outlineOf(corners.slice(0, 2))).toBeNull();
	});
});
