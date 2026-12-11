import { describe, expect, it } from 'vitest';
import {
	around,
	columnsFor,
	eastEdge,
	lonNear,
	viewArea,
	wrap
} from '$lib/field-types/location/map-places';

describe('the places on a map', () => {
	it('cuts the longer side into squares about 64 pixels wide', () => {
		expect(columnsFor(640, 320)).toBe(10);
		expect(columnsFor(320, 960)).toBe(15);
		expect(columnsFor(10, 10)).toBe(1);
		expect(columnsFor(9000, 100)).toBe(32);
	});

	it('brings a longitude back round the world', () => {
		expect(wrap(190)).toBe(-170);
		expect(wrap(-190)).toBe(170);
		expect(wrap(180)).toBe(180);
		expect(wrap(540)).toBe(-180);
	});

	it('names the part in view, across 180 degrees or all the way round', () => {
		expect(viewArea(-100, 170, 95, 190)).toEqual({
			south: -90,
			west: 170,
			north: 90,
			east: -170
		});
		expect(viewArea(0, -300, 10, 100)).toEqual({ south: 0, west: -180, north: 10, east: 180 });
	});

	it('draws a marker on the copy of the world being looked at', () => {
		expect(lonNear(-179, 180)).toBe(181);
		expect(lonNear(10, 0)).toBe(10);
	});

	it('holds every group in one box', () => {
		const crossing = { south: 0, west: 179, north: 1, east: -179 };
		expect(eastEdge(crossing)).toBe(181);
		expect(around([])).toBeNull();
		expect(around([crossing, { south: -5, west: 10, north: 0, east: 20 }])).toEqual({
			south: -5,
			west: 10,
			north: 1,
			east: 181
		});
	});
});
