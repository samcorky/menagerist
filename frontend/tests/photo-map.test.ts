import { describe, expect, it } from 'vitest';
import { groupPhotos, type PhotoPlace } from '$lib/photo-map';

const photo = (id: string, lat: number, lon: number): PhotoPlace => ({
	id,
	name: `${id}.jpg`,
	thumbnail: null,
	lat,
	lon
});
const WORLD = { south: -90, west: -180, north: 90, east: 180 };

describe('groupPhotos', () => {
	it('gives each photo of a spread-out set its own marker', () => {
		const groups = groupPhotos([photo('a', 51.5, -0.1), photo('b', -33.9, 151.2)], WORLD, 8);

		expect(groups.map((g) => g.count)).toEqual([1, 1]);
	});

	it('shares a marker between photos in one square, at their middle', () => {
		const [group] = groupPhotos([photo('a', 51.5, -0.1), photo('b', 51.6, -0.2)], WORLD, 8);

		expect(group.count).toBe(2);
		expect(group.items.map((i) => i.name)).toEqual(['a.jpg', 'b.jpg']);
		expect(group.lat).toBeCloseTo(51.55);
		expect(group.area).toEqual({ south: 51.5, north: 51.6, west: -0.2, east: -0.1 });
	});

	it('leaves out photos outside the view', () => {
		const view = { south: 50, west: -5, north: 52, east: 1 };

		const groups = groupPhotos([photo('in', 51.5, -0.1), photo('out', 40, 10)], view, 8);

		expect(groups.map((g) => g.items[0].id)).toEqual(['in']);
	});

	it('reads a view that crosses the 180th meridian', () => {
		const view = { south: -20, west: 170, north: 20, east: -170 };

		const groups = groupPhotos([photo('fiji', -17.7, 178.1), photo('samoa', -13.8, -172)], view, 4);

		expect(groups.flatMap((g) => g.items.map((i) => i.id)).sort()).toEqual(['fiji', 'samoa']);
	});

	it('keeps a photo on the edge of the view', () => {
		expect(groupPhotos([photo('edge', 90, 180)], WORLD, 8)).toHaveLength(1);
	});
});
