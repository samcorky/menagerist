import { describe, expect, it } from 'vitest';
import type { ImportUndoResponse, ItemImportResponse } from '$lib/api/client';
import {
	importLine,
	isBusy,
	isUndoing,
	keptReason,
	undoneText,
	undoQuestion
} from '$lib/import-undo';

const NOTHING: ImportUndoResponse = {
	items_removed: 0,
	items_reverted: 0,
	items_restored: 0,
	connections_removed: 0,
	files_removed: 0,
	types_removed: 0,
	collections_removed: 0,
	kept_count: 0,
	kept: []
};

function imported(over: Partial<ItemImportResponse> = {}): ItemImportResponse {
	return {
		id: 'i',
		filename: 'discs.csv',
		size: 10,
		kind: 'csv',
		status: 'succeeded',
		result: { items_added: 1204, connections_added: 0 },
		created_at: '2026-12-25T12:00:00Z',
		expires_at: '2027-01-24T12:00:00Z',
		...over
	} as ItemImportResponse;
}

describe('importLine', () => {
	it('says what became of each import', () => {
		expect(importLine(imported())).toBe('Added 1,204 items');
		const nothing = { items_added: 0, connections_added: 0 } as ItemImportResponse['result'];
		expect(importLine(imported({ result: nothing }))).toBe('There was nothing new to add');
		// An exported file can bring only types or collections, which are not counted.
		expect(importLine(imported({ kind: 'bundle', result: nothing }))).toBe('Imported the file');
		expect(importLine(imported({ result: null }))).toBe('Imported the file');
		expect(importLine(imported({ status: 'queued' }))).toBe('Waiting to be imported');
		expect(importLine(imported({ status: 'running' }))).toBe('Being imported now');
		expect(importLine(imported({ status: 'failed', failure: 'It stopped.' }))).toBe('It stopped.');
		expect(importLine(imported({ status: 'failed', failure: null }))).toBe(
			"The items couldn't be added"
		);
		expect(importLine(imported({ status: 'undone', undo: null }))).toBe('Undone');
		expect(importLine(imported({ status: 'undoing' }))).toBe('');
	});

	it('knows which are under way', () => {
		expect(isBusy(imported({ status: 'undo_queued' }))).toBe(true);
		expect(isBusy(imported({ status: 'undone' }))).toBe(false);
		expect(isUndoing(imported({ status: 'running' }))).toBe(false);
		expect(isUndoing(imported({ status: 'undoing' }))).toBe(true);
	});
});

describe('undoneText', () => {
	it('lists what was taken back', () => {
		expect(
			undoneText({
				...NOTHING,
				items_removed: 1204,
				items_reverted: 2,
				connections_removed: 1,
				files_removed: 3
			})
		).toBe(
			'Undone: 1,204 items moved to Recently deleted, 2 items put back as they were, 1 connection removed, 3 pictures and files removed'
		);
		expect(undoneText({ ...NOTHING, items_reverted: 1 })).toBe('Undone: 1 item put back as it was');
	});

	it('says so when nothing was left', () => {
		expect(undoneText(NOTHING)).toBe('Undone: there was nothing left to undo');
	});
});

describe('keptReason', () => {
	it('gives the reason in the terms of what was kept', () => {
		expect(keptReason({ kind: 'item', reason: 'edited' })).toBe('Item, changed since');
		expect(keptReason({ kind: 'item', reason: 'in_use' })).toBe(
			'Item, has a connection, file or collection you added'
		);
		expect(keptReason({ kind: 'connection', reason: 'in_use' })).toBe(
			'Connection, has a file of its own'
		);
		expect(keptReason({ kind: 'item_type', reason: 'in_use' })).toBe('Item type, still in use');
		expect(keptReason({ kind: 'item_type', reason: 'needed' })).toBe(
			'Item type, needed to restore items later'
		);
		expect(keptReason({ kind: 'relationship_type', reason: 'needed' })).toBe(
			'Connection type, needed to restore connections later'
		);
		expect(keptReason({ kind: 'file', reason: 'not_allowed' })).toBe("File, couldn't be undone");
	});
});

describe('undoQuestion', () => {
	it('says what will happen to what the import did', () => {
		expect(undoQuestion(imported())).toBe(
			'Undo this import? 1,204 items move to Recently deleted. Anything you have changed or used since is kept.'
		);
		expect(
			undoQuestion(
				imported({
					result: {
						items_added: 1,
						items_updated: 2,
						items_deleted: 3,
						connections_added: 4,
						files_added: 5
					} as ItemImportResponse['result']
				})
			)
		).toBe(
			'Undo this import? 1 item moves to Recently deleted. Items it changed get their old values back, items it deleted come back, connections it added are removed, pictures and files it added go too. Anything you have changed or used since is kept.'
		);
	});

	it('names the types and collections an exported file can bring', () => {
		expect(undoQuestion(imported({ kind: 'bundle' }))).toContain(
			'Item types, connection types and collections it made are removed if nothing uses them.'
		);
	});

	it('does not count what a stopped import added', () => {
		expect(undoQuestion(imported({ status: 'failed', result: null }))).toContain(
			'What it added is taken back'
		);
	});
});
