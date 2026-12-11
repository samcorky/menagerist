import type { Position } from './parse';

// Open Location Code, "Plus Codes" (https://github.com/google/open-location-code). A full code
// holds its position, so it is read here; nothing is looked up.
const DIGITS = '23456789CFGHJMPQRVWX';
// Eight digits, "+", then none or at least two. The first pair is limited to the globe.
const FULL = /^[2-9C][2-9CFGHJMPQRV][2-9CFGHJMPQRVWX]{6}\+([2-9CFGHJMPQRVWX]{2,7})?$/i;
const SHORT = /^[2-9CFGHJMPQRVWX]{2,6}\+[2-9CFGHJMPQRVWX]{0,7}(?=[\s,]|$)/i;

/** The middle of the area a full code names, or null if the text is not one. */
export function decodePlusCode(text: string): Position | null {
	const code = text.trim().toUpperCase();
	if (!FULL.test(code)) return null;
	const digits = [...code.replace('+', '')].map((c) => DIGITS.indexOf(c));
	let lat = -90;
	let lon = -180;
	// Five pairs, each twenty times finer than the last.
	let height = 400;
	let width = 400;
	for (let i = 0; i < Math.min(digits.length, 10); i += 2) {
		height /= 20;
		width /= 20;
		lat += digits[i] * height;
		lon += digits[i + 1] * width;
	}
	// Any further digit picks one cell of a grid five high and four wide.
	for (const digit of digits.slice(10)) {
		height /= 5;
		width /= 4;
		lat += Math.floor(digit / 4) * height;
		lon += (digit % 4) * width;
	}
	return { lat: lat + height / 2, lon: lon + width / 2 };
}

/** A code shortened against a town ("GV2Q+8X London"), which cannot be placed without it. */
export function isShortPlusCode(text: string): boolean {
	return SHORT.test(text.trim());
}
