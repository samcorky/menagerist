import type { ExportContentsResponse } from '$lib/api/client';

// In the order a person thinks of them, with collector-facing names (design §24).
const KINDS: [key: keyof ExportContentsResponse, one: string, many: string][] = [
	['items', 'item', 'items'],
	['connections', 'connection', 'connections'],
	['collections', 'collection', 'collections'],
	['item_types', 'item type', 'item types'],
	['connection_types', 'connection type', 'connection types'],
	['saved_fields', 'saved field', 'saved fields']
];

/** "3 items, 1 connection and 2 item types": what an export's file holds. */
export function contentsList(contents: ExportContentsResponse): string {
	const parts = KINDS.filter(([key]) => contents[key] > 0).map(([key, one, many]) => {
		const n = contents[key];
		return `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`;
	});
	if (parts.length === 0) return 'nothing';
	if (parts.length === 1) return parts[0];
	return `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}

/** The sentence the export step opens with. */
export function contentsText(contents: ExportContentsResponse): string {
	return `The file will hold ${contentsList(contents)}.`;
}
