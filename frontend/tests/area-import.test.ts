// An area read from a GeoJSON file.
import { describe, expect, it } from 'vitest';

import { MAX_POINTS, readArea } from '$lib/field-types/location/area-import';

const open = [
	[-1, 50],
	[0, 50],
	[0, 51, 12]
];
const ring = [
	[-1, 50],
	[0, 50],
	[0, 51],
	[-1, 50]
];
const polygon = { type: 'Polygon', coordinates: [open] };
const read = (value: unknown) => readArea(JSON.stringify(value));

describe('readArea', () => {
	it('reads a polygon, closing its ring and leaving out heights', () => {
		expect(read(polygon)).toEqual({ outline: [[ring]], name: null });
	});

	it('gathers every polygon wherever the file nests them', () => {
		const file = {
			type: 'FeatureCollection',
			features: [
				{ type: 'Feature', geometry: polygon },
				{
					type: 'Feature',
					geometry: {
						type: 'GeometryCollection',
						geometries: [{ type: 'MultiPolygon', coordinates: [[ring], [ring]] }]
					}
				},
				{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] } }
			]
		};
		expect(read(file)).toMatchObject({ outline: [[ring], [ring], [ring]] });
	});

	it('keeps a hole with its polygon', () => {
		const holed = { type: 'Polygon', coordinates: [ring, open] };

		expect(read(holed)).toMatchObject({ outline: [[ring, ring]] });
	});

	it.each([
		{ type: 'Feature', properties: { name: ' Top field ' }, geometry: polygon },
		{ ...polygon, name: 'Top field' },
		{
			type: 'FeatureCollection',
			features: [{ type: 'Feature', properties: { name: 'Top field' }, geometry: polygon }]
		}
	])('takes the name the file gives', (file) => {
		expect(read(file)).toMatchObject({ name: 'Top field' });
	});

	it('says why a file cannot be used', () => {
		expect(readArea('not json')).toContain('not GeoJSON');
		expect(read({ type: 'Point', coordinates: [0, 0] })).toContain('no polygon');
		expect(read(null)).toContain('no polygon');
		const bad = [
			[[0, 0]],
			[],
			[
				[0, 0],
				[500, 0],
				[1, 1]
			],
			[
				[0, 0],
				['1', 0],
				[1, 1]
			]
		];
		for (const corners of bad) {
			expect(read({ type: 'Polygon', coordinates: [corners] })).toContain('corner');
		}
		expect(read({ type: 'Polygon', coordinates: [] })).toContain('corner');
		const long = Array.from({ length: MAX_POINTS }, (_, i) => [i / 1000, 0]);
		expect(read({ type: 'Polygon', coordinates: [long] })).toContain('Simplify');
	});
});
