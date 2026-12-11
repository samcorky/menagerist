import { describe, expect, it } from 'vitest';
import { sourcePlacesBody } from '$lib/combined-review';
import { placesBody, withoutPlace, withPlace } from '$lib/place-choices';

const truro = { lat: 50.2632, lon: -5.051, label: 'Truro, Cornwall' };

describe('place choices', () => {
	it('remembers the name each place was looked up from', () => {
		const chosen = withPlace({}, 'birth_place', 'Truro', truro);

		expect(chosen).toEqual({ birth_place: { from: 'Truro', place: truro } });
	});

	it('sends only the places, and nothing when there are none', () => {
		const chosen = withPlace({}, 'birth_place', 'Truro', truro);

		expect(placesBody(chosen)).toEqual({ birth_place: truro });
		expect(placesBody(withoutPlace(chosen, 'birth_place'))).toEqual({});
	});
});

describe('sourcePlacesBody', () => {
	it('leaves out a source with nothing chosen', () => {
		const tmdb = withPlace({}, 'place_of_birth', 'Truro', truro);

		expect(sourcePlacesBody({ tmdb, wikidata: {} })).toEqual({ tmdb: { place_of_birth: truro } });
	});
});
