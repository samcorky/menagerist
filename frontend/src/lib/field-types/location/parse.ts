import { roundCoordinate } from './format';
import { decodePlusCode, isShortPlusCode } from './plus-code';

/** A point read from what someone typed or pasted. Nothing is ever fetched to read it. */
export type Position = { lat: number; lon: number; accuracy?: number };

const NUMBER = String.raw`[+-]?\d+(?:\.\d+)?`;
const PAIR = new RegExp(
	String.raw`^\(?\s*(${NUMBER})\s*°?\s*([NS])?\s*(?:[,;]\s*|\s+)(${NUMBER})\s*°?\s*([EW])?\s*\)?$`,
	'i'
);

/** "51.5, -0.12", "51.5 -0.12" or "51.5° N, 0.12° W". Ranges are the field's to check. */
function pair(text: string | null | undefined): Position | null {
	const found = text ? PAIR.exec(text.trim()) : null;
	if (!found) return null;
	const [, lat, northing, lon, easting] = found;
	const sign = (value: string, hemisphere: string | undefined) =>
		hemisphere && /[sw]/i.test(hemisphere) ? -Math.abs(Number(value)) : Number(value);
	return { lat: sign(lat, northing), lon: sign(lon, easting) };
}

/** A `geo:` link; Android writes `geo:0,0?q=lat,lon(Name)` for a marked place. */
function geoLink(text: string): Position | null {
	const [path, query = ''] = text.slice('geo:'.length).split('?');
	const [coordinates, ...settings] = path.split(';');
	const marked = pair(new URLSearchParams(query).get('q')?.replace(/\(.*\)$/, ''));
	if (marked) return marked;
	const point = pair(coordinates.split(',').slice(0, 2).join(','));
	const accuracy = Number(settings.find((s) => s.startsWith('u='))?.slice(2));
	return point && accuracy > 0 ? { ...point, accuracy } : point;
}

function decoded(text: string): string {
	try {
		return decodeURIComponent(text.replace(/\+/g, ' '));
	} catch {
		return text;
	}
}

// The marked pin comes before the middle of the view, which is wherever the map was scrolled to.
function googleLink(url: URL): Position | null {
	const path = decoded(url.pathname + url.hash);
	const pins = [...path.matchAll(new RegExp(`!3d(${NUMBER})!4d(${NUMBER})`, 'g'))];
	const pin = pins.at(-1);
	if (pin) return pair(`${pin[1]},${pin[2]}`);
	for (const name of ['q', 'query', 'll', 'destination']) {
		const point = pair(url.searchParams.get(name));
		if (point) return point;
	}
	const named = /\/(?:search|place|dir)\/([^/]+)/.exec(path);
	const view = new RegExp(`@(${NUMBER}),(${NUMBER})`).exec(path);
	return pair(named?.[1]) ?? (view ? pair(`${view[1]},${view[2]}`) : null);
}

function openStreetMapLink(url: URL): Position | null {
	const marker = pair(`${url.searchParams.get('mlat')},${url.searchParams.get('mlon')}`);
	if (marker) return marker;
	const view = new RegExp(`map=\\d+(?:\\.\\d+)?/(${NUMBER})/(${NUMBER})`).exec(url.hash);
	return view ? pair(`${view[1]},${view[2]}`) : null;
}

function mapLink(url: URL): Position | null {
	const host = url.hostname.replace(/^www\./, '');
	if (/^(maps\.)?google(\.[a-z]{2,3}){1,2}$/.test(host)) return googleLink(url);
	if (host === 'openstreetmap.org') return openStreetMapLink(url);
	if (host === 'maps.apple.com') {
		return (
			['coordinate', 'll', 'q'].map((n) => pair(url.searchParams.get(n))).find(Boolean) ?? null
		);
	}
	if (host === 'bing.com') return pair(url.searchParams.get('cp')?.replace('~', ','));
	return null;
}

/** Share links that only the service can expand, so they hold no position to read. */
function isShortMapLink(text: string): boolean {
	return /^https?:\/\/(maps\.app\.goo\.gl|goo\.gl\/maps|osm\.org\/go|maps\.apple\/p)(\/|$)/i.test(
		text.trim()
	);
}

const WHAT3WORDS = /^(\/\/\/|https?:\/\/(w3w\.co|(www\.)?what3words\.com)\/)\p{L}+(\.\p{L}+){2}$/iu;

/** Why something recognisable holds no position here, or "" when there is nothing to add. */
export function whyUnreadable(text: string): string {
	if (isShortMapLink(text)) {
		return 'Short links hold no position. Open it, then copy the address from the browser.';
	}
	if (WHAT3WORDS.test(text.trim())) {
		return 'what3words addresses cannot be read here. Add coordinates, and keep the words as the place name.';
	}
	if (isShortPlusCode(text)) {
		return 'Shortened Plus Codes cannot be read yet. Paste the full code, a map link or coordinates.';
	}
	return '';
}

/** The point in coordinates, a Plus Code, a `geo:` link or a map link, or null if none. */
export function parsePosition(text: string): Position | null {
	const trimmed = text.trim();
	if (/^geo:/i.test(trimmed)) return geoLink(trimmed);
	if (!/^https?:\/\//i.test(trimmed)) return pair(trimmed) ?? decodePlusCode(trimmed);
	try {
		return mapLink(new URL(trimmed));
	} catch {
		return null;
	}
}

/**
 * The parts a location holds for what is in the position box. Text that cannot be read is kept
 * as the latitude, so the form says what is wrong and the server refuses to save it.
 */
export function positionParts(text: string): Record<string, string> {
	const point = parsePosition(text);
	if (!point) return text.trim() ? { lat: text } : {};
	return {
		lat: String(roundCoordinate(point.lat)),
		lon: String(roundCoordinate(point.lon)),
		...(point.accuracy ? { accuracy_m: String(Math.round(point.accuracy)) } : {})
	};
}
