import { deflateSync } from 'node:zlib';
import { expect, type APIRequestContext, type Page } from './fixtures';

/** A big picture to upload, and what the page asks for once it is an item's cover. */
const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
	let c = n;
	for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
	return c >>> 0;
});
function crc(data: Buffer): number {
	let c = 0xffffffff;
	for (const byte of data) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
	return (c ^ 0xffffffff) >>> 0;
}
function chunk(type: string, data: Buffer): Buffer {
	const body = Buffer.concat([Buffer.from(type), data]);
	const head = Buffer.alloc(4);
	head.writeUInt32BE(data.length);
	const tail = Buffer.alloc(4);
	tail.writeUInt32BE(crc(body));
	return Buffer.concat([head, body, tail]);
}
/** A plain-coloured RGB picture, big enough to be kept at every thumbnail size. */
export function photo(width: number, height: number): Buffer {
	const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(width * 3, 0x66)]);
	const header = Buffer.alloc(13);
	header.writeUInt32BE(width, 0);
	header.writeUInt32BE(height, 4);
	header.set([8, 2, 0, 0, 0], 8);
	return Buffer.concat([
		Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
		chunk('IHDR', header),
		chunk('IDAT', deflateSync(Buffer.concat(Array.from({ length: height }, () => row)))),
		chunk('IEND', Buffer.alloc(0))
	]);
}

export async function itemWithPhoto(
	request: APIRequestContext,
	makeItem: (request: APIRequestContext, name: string) => Promise<{ id: string }>,
	name: string
) {
	const item = await makeItem(request, name);
	const res = await request.post('/api/v1/media/attachments', {
		multipart: {
			file: { name: 'big.png', mimeType: 'image/png', buffer: photo(1500, 1000) },
			target_type: 'node',
			target_id: item.id
		}
	});
	expect(res.ok(), await res.text()).toBeTruthy();
	const attachment = (await res.json()) as { asset_id: string };
	const cover = await request.post(`/api/v1/media/${attachment.asset_id}/attachments/cover`, {
		data: { target_type: 'node', target_id: item.id }
	});
	expect(cover.ok(), await cover.text()).toBeTruthy();
	return { item, assetId: attachment.asset_id };
}

/** The thumbnails the page asks for, by the size in their address (none for the small one). */
export function watchThumbnails(page: Page) {
	const sizes: string[] = [];
	page.on('request', (request) => {
		const url = new URL(request.url());
		if (url.pathname.endsWith('/thumbnail')) sizes.push(url.searchParams.get('size') ?? 'small');
	});
	return sizes;
}
