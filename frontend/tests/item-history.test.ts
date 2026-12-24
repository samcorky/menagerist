import { describe, expect, it } from 'vitest';
import type {
	CollectionHistoryEntryResponse,
	HistoryEntryResponse,
	PresetHistoryEntryResponse,
	SettingsHistoryEntryResponse
} from '../src/lib/api/client';
import type { JsonSchemaProperty } from '../src/lib/schema-types';
import {
	describeCollectionEntry,
	describeEntry,
	describePresetEntry,
	describeSettingsEntry,
	describeTypeEntry,
	fieldName,
	fitsField,
	historyValue,
	otherItem,
	undoRunSummary,
	undoSummary,
	linkUndoSummary
} from '../src/lib/item-history';

const ME = 'me';
const ITEM = 'poster';

const entry = (over: Partial<HistoryEntryResponse> = {}): HistoryEntryResponse => ({
	id: 'e1',
	action: 'updated',
	subject_kind: 'item',
	subject_id: ITEM,
	item_ids: [ITEM],
	actor_id: ME,
	via_token: false,
	cause: 'edit',
	run_id: null,
	changes: {},
	created_at: '2026-12-04T10:00:00Z',
	...over
});

const context = {
	me: ME,
	itemId: ITEM,
	fieldLabel: (key: string) => (key === 'year' ? 'Year' : key),
	relationshipLabel: (slug: string, outgoing: boolean) =>
		slug === 'signed' ? (outgoing ? 'Signed' : 'Signed by') : slug,
	itemName: (id: string) => (id === 'val' ? 'Val Kilmer' : undefined)
};

describe('historyValue', () => {
	it('reads each kind of value in words', () => {
		expect(historyValue(true)).toBe('Yes');
		expect(historyValue(null)).toBe('empty');
		expect(historyValue(['a', 'b'])).toBe('a, b');
		expect(historyValue({ amount: '5.00', currency: 'GBP' })).toBe('5.00 GBP');
		expect(historyValue([{ a: 1 }, { a: 2 }])).toBe('2 rows');
		expect(historyValue('')).toBe('empty');
	});
});

describe('describeEntry', () => {
	it('lists what changed, with what it was and became', () => {
		const told = describeEntry(
			entry({
				changes: { name: { old: 'Alien', new: 'Aliens' }, 'attributes.year': { new: 1986 } }
			}),
			context
		);

		expect(told.title).toBe('Changed');
		expect(told.by).toBe('You');
		expect(told.rows).toMatchObject([
			{ label: 'Name', was: 'Alien', now: 'Aliens' },
			{ label: 'Year', was: null, now: '1986' }
		]);
	});

	it('says why a change was not simply an edit, and who else made one', () => {
		expect(describeEntry(entry({ cause: 'enrichment' }), context).by).toBe('You, from a source');
		expect(describeEntry(entry({ actor_id: 'other', via_token: true }), context).by).toBe(
			'Someone else, with an access token'
		);
		expect(describeEntry(entry({ cause: 'bulk' }), context).by).toBe('You, in a bulk action');
	});

	it('does not list every starting value of a new item', () => {
		const told = describeEntry(
			entry({ action: 'created', changes: { name: { new: 'Alien' } } }),
			context
		);

		expect([told.title, told.rows]).toEqual(['Created', []]);
	});

	it('names a connection by how this item reads it, and the other item', () => {
		const added = entry({
			action: 'added',
			subject_kind: 'connection',
			item_ids: ['val', ITEM],
			changes: { type: { new: 'signed' } }
		});

		expect(describeEntry(added, context).title).toBe('Connected: Signed by Val Kilmer');
		expect(
			describeEntry({ ...added, action: 'removed', changes: { type: { old: 'signed' } } }, context)
				.title
		).toBe('Disconnected: Signed by Val Kilmer');
		expect(otherItem(added, ITEM)).toBe('val');
	});

	it('still reads a connection change that names neither type nor a known item', () => {
		const changed = entry({
			subject_kind: 'connection',
			item_ids: [ITEM, 'gone'],
			changes: { 'attributes.year': { old: 1, new: 2 } }
		});

		const told = describeEntry(changed, context);

		expect(told.title).toBe('Connection changed with another item');
		expect(told.rows).toMatchObject([{ label: 'Year', was: '1', now: '2' }]);
	});
});

describe('describeEntry with field types', () => {
	const props = {
		paid: {
			title: 'Paid',
			type: 'object',
			properties: { value: { type: 'number' }, currency: { type: 'string' } },
			'x-menagerist': { kind: 'money' }
		},
		stars: {
			title: 'Stars',
			type: 'number',
			minimum: 1,
			maximum: 5,
			'x-menagerist': { kind: 'rating' }
		},
		todo: {
			title: 'To do',
			type: 'array',
			items: {
				type: 'object',
				properties: { text: { type: 'string' }, done: { type: 'boolean' } }
			},
			'x-menagerist': { kind: 'checklist' }
		}
	} as unknown as Record<string, JsonSchemaProperty>;
	const typed = {
		...context,
		fieldLabel: (key: string) => (props[key] as { title: string } | undefined)?.title ?? key,
		fieldProp: (key: string) => props[key]
	};
	const rowsFor = (changes: HistoryEntryResponse['changes']) =>
		describeEntry(entry({ changes }), typed).rows;

	it("words a value with its field type's own formatter", () => {
		const [paid] = rowsFor({ 'attributes.paid': { new: { value: 45, currency: 'GBP' } } });

		expect(paid.now).toBe('£45.00');
	});

	it('keeps the value and its field so a rating can be drawn as stars', () => {
		const [stars] = rowsFor({ 'attributes.stars': { old: 3, new: 5 } });

		expect([stars.newValue, stars.oldValue, stars.prop]).toEqual([5, 3, props.stars]);
	});

	it('says what was ticked, added and removed on a checklist', () => {
		const [todo] = rowsFor({
			'attributes.todo': {
				old: [
					{ text: 'Frame it', done: false },
					{ text: 'Insure it', done: true }
				],
				new: [
					{ text: 'Frame it', done: true },
					{ text: 'Photograph it', done: false }
				]
			}
		});

		expect(todo.notes).toEqual(['Ticked: Frame it', 'Added: Photograph it', 'Removed: Insure it']);
	});

	it('says what joined and left a list such as tags', () => {
		const [tags] = rowsFor({ tags: { old: ['actor', 'old'], new: ['actor', 'signed'] } });

		expect(tags.notes).toEqual(['Added: signed', 'Removed: old']);
	});
});

describe('a field whose type has changed since', () => {
	const rating = {
		title: 'Condition',
		type: 'number',
		minimum: 1,
		maximum: 5,
		'x-menagerist': { kind: 'rating' }
	} as unknown as JsonSchemaProperty;

	it('words an old value that no longer fits as it was stored, without drawing it', () => {
		expect(fitsField('good', rating)).toBe(false);
		expect(fitsField(4, rating)).toBe(true);

		const [row] = describeEntry(
			entry({ changes: { 'attributes.condition': { old: 'good', new: 4 } } }),
			{
				...context,
				fieldProp: () => rating
			}
		).rows;

		expect(row.was).toBe('good');
	});

	it('words a picture or file by what happened to it', () => {
		const media = (
			action: HistoryEntryResponse['action'],
			changes: HistoryEntryResponse['changes']
		) => describeEntry(entry({ subject_kind: 'media', action, changes }), context);
		const photo = { filename: { new: 'a.jpg' }, content_type: { new: 'image/jpeg' } };

		expect(media('added', photo).title).toBe('Photo added: a.jpg');
		expect(media('added', photo).rows).toEqual([]);
		expect(
			media('removed', { filename: { old: 'a.pdf' }, content_type: { old: 'application/pdf' } })
				.title
		).toBe('File removed: a.pdf');
		expect(media('updated', { filename: { old: 'a.jpg', new: 'b.jpg' } }).title).toBe(
			'File renamed: a.jpg to b.jpg'
		);
		expect(media('updated', { cover: { old: false, new: true } }).title).toBe('Made the cover');
		expect(media('updated', { cover: { old: true, new: false } }).title).toBe(
			'No longer the cover'
		);
		expect(media('updated', {}).title).toBe('File changed: a file');
	});

	it('words the undo of a match to a source', () => {
		expect(undoSummary([], [], context.fieldLabel, 'link_taken_off').title).toBe(
			'Match to the source removed'
		);
		expect(undoSummary([], [], context.fieldLabel, 'link_put_back').title).toBe(
			'Match to the source put back'
		);
		expect(linkUndoSummary(['fields.year'], []).title).toBe('Match put back');
		expect(linkUndoSummary([], [{ field: 'link', reason: 'changed_since' }])).toEqual({
			title: 'Nothing was put back',
			description: 'The match has changed since, so it was left as it is.'
		});
		expect(linkUndoSummary([], [])).toEqual({ title: 'Nothing was put back' });
	});

	it('words a match to a source by the source it names', () => {
		const link = (
			action: HistoryEntryResponse['action'],
			changes: HistoryEntryResponse['changes']
		) => describeEntry(entry({ subject_kind: 'enrichment_link', action, changes }), context);

		expect(link('added', { provider: { new: 'tmdb' } }).title).toBe('Matched to tmdb');
		expect(link('added', { provider: { new: 'tmdb' } }).rows).toEqual([]);
		expect(link('removed', { provider: { old: 'tmdb' } }).title).toBe('Unmatched from tmdb');
		expect(link('updated', { 'fields.year': { new: 'h' } }).title).toBe(
			'Match to a source updated'
		);
		expect(link('added', {}).title).toBe('Matched to a source');
		expect(link('removed', {}).title).toBe('Unmatched');
	});

	it('knows which stored shapes each type holds', () => {
		const typed = (type: string) => ({ title: 't', type }) as unknown as JsonSchemaProperty;

		expect(fitsField(true, typed('boolean'))).toBe(true);
		expect(fitsField(1, typed('number'))).toBe(true);
		expect(fitsField(['a'], typed('array'))).toBe(true);
		expect(fitsField({}, typed('object'))).toBe(true);
		expect(fitsField(['a'], typed('object'))).toBe(false);
		expect(fitsField(null, typed('string'))).toBe(false);
		expect(fitsField(3, typed('string'))).toBe(false);
	});
});

describe('describeTypeEntry', () => {
	const typed = (
		action: HistoryEntryResponse['action'],
		changes: HistoryEntryResponse['changes']
	) => entry({ subject_kind: 'node_type', action, item_ids: [], changes });
	const told = (e: HistoryEntryResponse, things: 'items' | 'connections' = 'items') =>
		describeTypeEntry(e, { me: ME, things });

	it('words a type made or deleted by its title alone', () => {
		expect(told(typed('created', { label: { new: 'Film' } }))).toMatchObject({
			title: 'Created',
			by: 'You',
			rows: []
		});
		expect(told(typed('deleted', {})).title).toBe('Deleted');
	});

	it('words a purge by the field and what it was removed from', () => {
		const purged = typed('purged', { purged: { new: 'rows.cell' } });

		expect(told(purged).title).toBe('Values of rows.cell removed from every item');
		expect(told(purged, 'connections').title).toBe(
			'Values of rows.cell removed from every connection'
		);
		expect(told(typed('purged', {})).title).toBe('Values of a field removed from every item');
	});

	it('lists what changed, naming each field by its title', () => {
		const rows = told(
			typed('updated', {
				label: { old: 'Film', new: 'Movie' },
				'settings.card_fit': { new: 'fit' },
				required: { old: [], new: ['year'] },
				'fields.year': {
					old: { type: 'integer', title: 'Year' },
					new: { type: 'integer', title: 'Released', minimum: 1900 }
				},
				'fields.region': { new: { type: 'string', title: 'Region' } },
				'fields.old': { old: { type: 'string' } },
				'fields.deep': { old: { items: { a: 1 } }, new: { items: { a: 2 } } },
				unknown_key: { new: 1 }
			})
		).rows;

		expect(rows).toMatchObject([
			{ label: 'Name', was: 'Film', now: 'Movie' },
			{ label: 'Setting card_fit', was: null, now: 'fit' },
			{ label: 'Required fields', was: 'empty', now: 'year' },
			{ label: 'Field Released', notes: ['title: Year to Released', 'minimum: empty to 1900'] },
			{ label: 'Field Region', notes: ['Added'] },
			{ label: 'Field old', notes: ['Removed'] },
			{ label: 'Field deep', notes: ['items changed'] },
			{ label: 'unknown_key', now: '1' }
		]);
	});
});

describe('an undo', () => {
	it('is titled as putting an earlier change back', () => {
		const told = describeEntry(
			entry({ cause: 'undo', undoes: 'e0', changes: { name: { old: 'B', new: 'A' } } }),
			context
		);
		expect(told.title).toBe('Put an earlier change back');
		expect(told.by).toBe('You');
		expect(told.rows).toHaveLength(1);
	});

	it('names a type field and a setting by their keys', () => {
		expect(fieldName('fields.year', context.fieldLabel)).toBe('Field year');
		expect(fieldName('settings.card_fit', context.fieldLabel)).toBe('Setting card_fit');
	});

	it('says when a file was taken off or put back', () => {
		expect(undoSummary([], [], context.fieldLabel, 'file_taken_off').title).toBe(
			'File taken off the item'
		);
		expect(undoSummary([], [], context.fieldLabel, 'file_put_back').title).toBe(
			'File put back on the item'
		);
		expect(undoSummary(['filename'], [], context.fieldLabel).title).toContain('File name');
	});

	it('says when a connection was taken away or brought back', () => {
		expect(undoSummary([], [], context.fieldLabel, 'taken_away').title).toBe(
			'Connection taken away'
		);
		expect(undoSummary([], [], context.fieldLabel, 'brought_back').title).toBe(
			'Connection brought back'
		);
	});

	it('names item fields and field keys the way the history does', () => {
		expect(fieldName('name', context.fieldLabel)).toBe('Name');
		expect(fieldName('attributes.year', context.fieldLabel)).toBe('Year');
		expect(fieldName('odd', context.fieldLabel)).toBe('odd');
	});

	it('says what was put back and what was left alone', () => {
		expect(undoSummary(['name'], [], context.fieldLabel)).toEqual({ title: 'Put back: Name' });
		expect(
			undoSummary(
				['name'],
				[
					{ field: 'attributes.year', reason: 'changed_since' },
					{ field: 'tags', reason: 'not_allowed' }
				],
				context.fieldLabel
			)
		).toEqual({
			title: 'Put back: Name',
			description: 'Year changed again since, so left as it is; Tags could not be put back.'
		});
		expect(
			undoSummary([], [{ field: 'name', reason: 'changed_since' }], context.fieldLabel).title
		).toBe('Nothing was put back');
	});
});

describe('undoing a bulk action', () => {
	const item = (restored: string[], reversed = false) => ({ restored, reversed, skipped: [] });

	it('counts the items put back and the ones left alone', () => {
		expect(undoRunSummary([item(['tags']), item(['tags'])])).toEqual({ title: 'Put back 2 items' });
		expect(undoRunSummary([item(['tags']), item([]), item([])])).toEqual({
			title: 'Put back 1 item',
			description: '2 items left as they are: changed again since, or not possible to put back.'
		});
		expect(undoRunSummary([item([], true)])).toEqual({ title: 'Put back 1 item' });
		expect(undoRunSummary([item([])]).title).toBe('Nothing was put back');
	});
});

describe('describeCollectionEntry', () => {
	const made = (
		action: CollectionHistoryEntryResponse['action'],
		changes: CollectionHistoryEntryResponse['changes']
	): CollectionHistoryEntryResponse => ({
		id: 'c1',
		action,
		actor_id: ME,
		via_token: false,
		cause: 'edit',
		run_id: null,
		changes,
		undoes: null,
		created_at: '2026-12-23T10:00:00Z'
	});
	const told = (e: CollectionHistoryEntryResponse) => describeCollectionEntry(e, { me: ME });

	it('words a collection made, deleted or restored by its title alone', () => {
		expect(told(made('created', { name: { new: 'Watchlist' } }))).toMatchObject({
			title: 'Created',
			by: 'You',
			rows: []
		});
		expect(told(made('deleted', {})).title).toBe('Deleted');
		expect(told(made('restored', {})).title).toBe('Restored');
	});

	it('words items joining or leaving by how many', () => {
		expect(told(made('items_added', { count: { new: 1 } })).title).toBe('Added 1 item');
		expect(told(made('items_added', { count: { new: 3 } })).title).toBe('Added 3 items');
		expect(told(made('items_removed', { count: { old: 2 } })).title).toBe('Removed 2 items');
	});

	it('lists a change by name, with a condition change as a note', () => {
		const changed = told(
			made('updated', {
				name: { old: 'Watchlist', new: 'Weekend' },
				definition: { old: { v: 1 }, new: { v: 2 } },
				slug: { old: 'a', new: 'b' }
			})
		);

		expect(changed.title).toBe('Changed');
		expect(changed.rows).toEqual([
			{ label: 'Name', was: 'Watchlist', now: 'Weekend' },
			{ label: 'Conditions', was: null, now: null, notes: ['Changed'] },
			{ label: 'Link name', was: 'a', now: 'b' }
		]);
	});

	it('names a change made another way, and one by someone else', () => {
		const bulk = { ...made('updated', {}), cause: 'bulk' as const, actor_id: 'other' };

		expect(told(bulk).by).toBe('Someone else, in a bulk action');
	});
});

describe('describeSettingsEntry', () => {
	const made = (
		action: SettingsHistoryEntryResponse['action'],
		changes: SettingsHistoryEntryResponse['changes']
	): SettingsHistoryEntryResponse => ({
		id: 's1',
		action,
		actor_id: ME,
		via_token: false,
		cause: 'edit',
		changes,
		created_at: '2026-12-23T10:00:00Z'
	});
	const told = (e: SettingsHistoryEntryResponse) =>
		describeSettingsEntry(e, { me: ME, title: (key) => `Title of ${key}` });

	it('lists each setting by its title, with what it was and became', () => {
		expect(told(made('updated', { 'a.b': { old: 3, new: 5 }, 'a.c': { new: 'x' } }))).toEqual({
			title: 'Changed',
			by: 'You',
			rows: [
				{ label: 'Title of a.b', was: '3', now: '5' },
				{ label: 'Title of a.c', was: 'the default', now: 'x' }
			]
		});
	});

	it('words a reset as going back to the default', () => {
		const reset = told(made('reset', { 'a.b': { old: 5 } }));

		expect(reset.title).toBe('Back to the default');
		expect(reset.rows).toEqual([{ label: 'Title of a.b', was: '5', now: 'the default' }]);
	});

	it('says when the system made the change', () => {
		expect(told({ ...made('updated', {}), cause: 'system', actor_id: 'x' }).by).toBe(
			'Someone else, by the system'
		);
	});
});

describe('undoSummary with names', () => {
	it('names a field by the map before it falls back to the key', () => {
		expect(
			undoSummary(['item_ids', 'definition'], [], (key) => key, null, {
				item_ids: 'Items',
				definition: 'Conditions'
			}).title
		).toBe('Put back: Items, Conditions');
	});
});

describe('describePresetEntry', () => {
	const made = (
		action: PresetHistoryEntryResponse['action'],
		changes: PresetHistoryEntryResponse['changes'],
		cause: PresetHistoryEntryResponse['cause'] = 'edit'
	): PresetHistoryEntryResponse => ({
		id: 'p1',
		action,
		actor_id: ME,
		via_token: false,
		cause,
		changes,
		created_at: '2026-12-23T10:00:00Z'
	});
	const told = (e: PresetHistoryEntryResponse) => describePresetEntry(e, { me: ME });

	it('words creation, import and deletion without rows', () => {
		expect(told(made('created', {})).title).toBe('Created');
		expect(told(made('created', {}, 'import')).title).toBe('Imported');
		expect(told(made('deleted', {})).title).toBe('Deleted');
	});

	it('lists a changed label and version, and says only that the contents changed', () => {
		expect(
			told(
				made('updated', {
					label: { old: 'Grades', new: 'Condition' },
					version: { old: 1, new: 2 },
					definition: { old: { options: ['a'] }, new: { options: ['b'] } }
				})
			).rows
		).toEqual([
			{ label: 'Label', was: 'Grades', now: 'Condition' },
			{ label: 'Version', was: '1', now: '2' },
			{ label: 'Contents', was: null, now: null, notes: ['Changed'] }
		]);
	});
});
