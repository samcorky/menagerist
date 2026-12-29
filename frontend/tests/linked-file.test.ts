import { describe, expect, it } from 'vitest';
import { looksLikeFile } from '$lib/linked-file';

describe('looksLikeFile', () => {
	it.each([
		'https://www.ti.com/lit/ds/symlink/na555.pdf',
		'https://www.st.com/resource/en/datasheet/lm317.PDF?ts=1#page=2',
		' http://example.com/manual.epub '
	])('offers a copy of %s', (url) => {
		expect(looksLikeFile(url)).toBe(true);
	});

	it.each([
		'https://www.digikey.co.uk/en/products/detail/LM317T/591677',
		'https://example.com/',
		'https://example.com/readme.txt',
		'https://example.com/.pdf',
		'ftp://example.com/a.pdf',
		'not a link',
		42,
		null
	])('does not offer a copy of %s', (url) => {
		expect(looksLikeFile(url)).toBe(false);
	});
});
