import { describe, expect, it } from 'vitest';
import { parsePosition, positionParts, whyUnreadable } from '$lib/field-types/location/parse';
import { decodePlusCode } from '$lib/field-types/location/plus-code';

const point = { lat: 51.5074, lon: -0.1278 };

describe('reading a position', () => {
	it.each([
		'51.5074, -0.1278',
		'51.5074 -0.1278',
		'(51.5074, -0.1278)',
		'51.5074° N, 0.1278° W',
		'geo:51.5074,-0.1278',
		'geo:0,0?q=51.5074,-0.1278(Parker%27s%20Records)',
		'https://www.google.com/maps/@51.5074,-0.1278,15z',
		'https://www.google.co.uk/maps/place/Somewhere/@50,1,17z/data=!3m1!3d51.5074!4d-0.1278',
		'https://maps.google.com/?q=51.5074,-0.1278',
		'https://www.google.com/maps/search/?api=1&query=51.5074%2C-0.1278',
		'https://www.google.com/maps/search/51.5074,+-0.1278',
		'https://www.openstreetmap.org/?mlat=51.5074&mlon=-0.1278#map=17/50/1',
		'https://www.openstreetmap.org/#map=17/51.5074/-0.1278',
		'https://maps.apple.com/?ll=51.5074,-0.1278&q=Somewhere',
		'https://maps.apple.com/place?coordinate=51.5074%2C-0.1278',
		'https://www.bing.com/maps?cp=51.5074~-0.1278'
	])('reads %s', (text) => {
		expect(parsePosition(text)).toEqual(point);
	});

	it('keeps the accuracy a geo link gives', () => {
		expect(parsePosition('geo:51.5074,-0.1278;u=35')).toEqual({ ...point, accuracy: 35 });
	});

	it('reads southern and eastern hemispheres', () => {
		expect(parsePosition('33.8568 S, 151.2153 E')).toEqual({ lat: -33.8568, lon: 151.2153 });
	});

	it.each([
		'',
		"Parker's Records",
		'51.5074',
		'51,5074, -0,1278',
		'https://example.com/?q=51.5074,-0.1278',
		'https://maps.app.goo.gl/abc123',
		'https://www.google.com/maps',
		'https://'
	])('reads nothing from "%s"', (text) => {
		expect(parsePosition(text)).toBeNull();
	});

	it.each([
		['https://maps.app.goo.gl/abc123', 'Short links'],
		['///filled.count.soap', 'what3words'],
		['https://w3w.co/filled.count.soap', 'what3words'],
		['GV2Q+8X London', 'Shortened Plus Codes']
	])('explains why %s cannot be read', (text, why) => {
		expect(parsePosition(text)).toBeNull();
		expect(whyUnreadable(text)).toContain(why);
	});

	it.each(['https://www.google.com/maps', 'www.example.com', '8FVC2222+22', 'Somewhere'])(
		'has nothing to explain about %s',
		(text) => {
			expect(whyUnreadable(text)).toBe('');
		}
	);

	it('gives the parts to store, keeping unreadable text to be refused', () => {
		expect(positionParts('51.50740949, -0.12780001')).toEqual({
			lat: '51.507409',
			lon: '-0.1278'
		});
		expect(positionParts('geo:1,2;u=3.6')).toEqual({ lat: '1', lon: '2', accuracy_m: '4' });
		expect(positionParts('nowhere')).toEqual({ lat: 'nowhere' });
		expect(positionParts('  ')).toEqual({});
	});
});

describe('reading a Plus Code', () => {
	it.each([
		['8FVC2222+22', 47.0, 8.0, 47.000125, 8.000125],
		['7FG49QCJ+2VX', 20.3701, 2.78221875, 20.370125, 2.78225],
		['7FG49QCJ+2VXGJ', 20.370113, 2.782234375, 20.370114, 2.78223632813],
		['4VCPPQGP+Q9', -41.273125, 174.785875, -41.273, 174.786],
		['22222222+22', -90.0, -180.0, -89.999875, -179.999875],
		['CFX3X2X2+X2', 89.999875, 1, 90, 1.000125],
		['4VXPHWHV+', -30.4225, 174.9425, -30.42, 174.945],
		['849VGJQF+VX7QR3J', 37.53966912, -122.375069824219, 37.53966916, -122.375069702148]
	])('puts %s in the middle of its area', (code, south, west, north, east) => {
		const point = decodePlusCode(code);

		expect(point?.lat).toBeCloseTo((south + north) / 2, 7);
		expect(point?.lon).toBeCloseTo((west + east) / 2, 7);
		expect(parsePosition(code.toLowerCase())).toEqual(point);
	});

	// A padded code names a whole region, not a place.
	it.each(['7FG49Q00+', '8FVC2222', 'WFVC2222+22', '8FVC2222+2', 'not a code'])(
		'reads nothing from %s',
		(code) => {
			expect(decodePlusCode(code)).toBeNull();
		}
	);
});
