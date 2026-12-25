import { crc32 } from 'node:zlib';

/** A zip of `members` with nothing compressed: enough to upload, without a dependency. */
export function storedZip(members: Record<string, Buffer>): Buffer {
	const bodies: Buffer[] = [];
	const directory: Buffer[] = [];
	let offset = 0;
	for (const [name, data] of Object.entries(members)) {
		const label = Buffer.from(name);
		const shared = Buffer.alloc(26);
		shared.writeUInt16LE(20, 0); // the version needed to read it
		shared.writeUInt16LE(0x21, 8); // 1 January 1980, the earliest date there is
		shared.writeUInt32LE(crc32(data), 10);
		shared.writeUInt32LE(data.length, 14);
		shared.writeUInt32LE(data.length, 18);
		shared.writeUInt16LE(label.length, 22);
		const body = Buffer.concat([Buffer.from('PK\x03\x04'), shared, label, data]);
		const rest = Buffer.alloc(14);
		rest.writeUInt32LE(offset, 10);
		directory.push(Buffer.from('PK\x01\x02\x14\x00'), shared, rest, label);
		bodies.push(body);
		offset += body.length;
	}
	const listing = Buffer.concat(directory);
	const end = Buffer.alloc(18);
	end.writeUInt16LE(bodies.length, 4);
	end.writeUInt16LE(bodies.length, 6);
	end.writeUInt32LE(listing.length, 8);
	end.writeUInt32LE(offset, 12);
	return Buffer.concat([...bodies, listing, Buffer.from('PK\x05\x06'), end]);
}
