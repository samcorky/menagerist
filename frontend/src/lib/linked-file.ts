/**
 * Whether a link looks like a file the item's Files could keep. The server decides from the
 * file's own bytes; this only chooses when to offer it, from the end of the address's path.
 */
const FILE_ENDINGS = new Set([
	'pdf',
	'epub',
	'jpg',
	'jpeg',
	'png',
	'gif',
	'webp',
	'avif',
	'heic',
	'tif',
	'tiff',
	'zip',
	'7z',
	'rar',
	'mp3',
	'm4a',
	'flac',
	'ogg',
	'wav',
	'mp4',
	'm4v',
	'mov',
	'mkv',
	'webm',
	'docx',
	'xlsx',
	'pptx'
]);

export function looksLikeFile(value: unknown): boolean {
	if (typeof value !== 'string') return false;
	let url: URL;
	try {
		url = new URL(value.trim());
	} catch {
		return false;
	}
	if (url.protocol !== 'http:' && url.protocol !== 'https:') return false;
	const last = url.pathname.split('/').pop() ?? '';
	const dot = last.lastIndexOf('.');
	return dot > 0 && FILE_ENDINGS.has(last.slice(dot + 1).toLowerCase());
}
