import type { ImportUndoResponse, ItemImportResponse, KeptEntryResponse } from '$lib/api/client';
import { addedText, bundleAddedText, filesText } from '$lib/csv-import';

const count = (n: number, one: string, many: string) =>
	`${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`;

/** Whether the worker has the import, or its undo, or will have. */
export function isBusy(item: Pick<ItemImportResponse, 'status'>): boolean {
	return ['queued', 'running', 'undo_queued', 'undoing'].includes(item.status);
}

export function isUndoing(item: Pick<ItemImportResponse, 'status'>): boolean {
	return item.status === 'undo_queued' || item.status === 'undoing';
}

/** What became of an import, in one line; empty while its progress is shown instead. */
export function importLine(item: ItemImportResponse): string {
	switch (item.status) {
		case 'queued':
			return 'Waiting to be imported';
		case 'running':
			return 'Being imported now';
		case 'succeeded':
			if (!item.result) return 'Imported the file';
			return (item.kind === 'bundle' ? bundleAddedText : addedText)(item.result);
		case 'failed':
			return item.failure ?? "The items couldn't be added";
		case 'undone':
			return item.undo ? undoneText(item.undo) : 'Undone';
		default:
			return '';
	}
}

/** "Undone: 118 items moved to Recently deleted, 40 connections removed". */
export function undoneText(undo: ImportUndoResponse): string {
	const parts = [
		[undo.items_removed, 'item', 'items', 'moved to Recently deleted'],
		[undo.items_reverted, 'item', 'items', 'put back as it was'],
		[undo.items_restored, 'item', 'items', 'restored'],
		[undo.connections_removed, 'connection', 'connections', 'removed'],
		[undo.collections_removed, 'collection', 'collections', 'removed'],
		[undo.types_removed, 'type', 'types', 'removed']
	] as const;
	const told = parts
		.filter(([n]) => n > 0)
		.map(([n, one, many, done]) => {
			const words = n > 1 ? done.replace('it was', 'they were') : done;
			return `${count(n, one, many)} ${words}`;
		});
	if (undo.files_removed > 0) told.push(`${filesText(undo.files_removed)} removed`);
	return told.length > 0 ? `Undone: ${told.join(', ')}` : 'Undone: there was nothing left to undo';
}

const KINDS: Record<KeptEntryResponse['kind'], string> = {
	item: 'Item',
	connection: 'Connection',
	file: 'File',
	item_type: 'Item type',
	relationship_type: 'Connection type',
	collection: 'Collection'
};

/** Why something was kept, such as "Item, changed since". */
export function keptReason(entry: Pick<KeptEntryResponse, 'kind' | 'reason'>): string {
	const type = entry.kind === 'item_type' || entry.kind === 'relationship_type';
	const why = {
		edited: 'changed since',
		in_use: type
			? 'still in use'
			: entry.kind === 'connection'
				? 'has a file of its own'
				: 'has a connection, file or collection you added',
		needed: `needed to restore ${entry.kind === 'item_type' ? 'items' : 'connections'} later`,
		not_allowed: "couldn't be undone"
	}[entry.reason];
	return `${KINDS[entry.kind]}, ${why}`;
}

/** What undoing an import will do, asked before it is done. */
export function undoQuestion(item: ItemImportResponse): string {
	const result = item.result;
	const does = [];
	// An import that stopped part-way does not know how far it got.
	if (!result) does.push('What it added is taken back, with items moved to Recently deleted.');
	else {
		if (result.items_added > 0) {
			does.push(`${count(result.items_added, 'item moves', 'items move')} to Recently deleted.`);
		}
		const others = [
			result.items_updated ? 'items it changed get their old values back' : null,
			result.items_deleted ? 'items it deleted come back' : null,
			result.connections_added ? 'connections it added are removed' : null,
			result.files_added ? 'pictures and files it added go too' : null
		].filter((part) => part !== null);
		if (others.length > 0) {
			const text = others.join(', ');
			does.push(`${text.charAt(0).toUpperCase()}${text.slice(1)}.`);
		}
	}
	if (item.kind === 'bundle') {
		does.push(
			'Item types, connection types and collections it made are removed if nothing uses them.'
		);
	}
	return ['Undo this import?', ...does, 'Anything you have changed or used since is kept.'].join(
		' '
	);
}
