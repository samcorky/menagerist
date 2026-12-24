import type {
	CollectionHistoryEntryResponse,
	PresetHistoryEntryResponse,
	HistoryEntryResponse,
	SettingsHistoryEntryResponse
} from '$lib/api/client';
import { descriptorForProp } from '$lib/field-types';
import type { JsonSchemaProperty } from '$lib/schema-types';

// The words an item's history is shown in.

export type HistoryContext = {
	/** The signed-in account's id, to say "You". */
	me: string | null;
	/** The item whose history this is. */
	itemId: string;
	fieldLabel: (key: string) => string;
	/** The field's definition, where it still has one, to word its values as its type does. */
	fieldProp?: (key: string) => JsonSchemaProperty | undefined;
	/** How this item reads a relationship: `outgoing` where the connection starts here. */
	relationshipLabel: (slug: string, outgoing: boolean) => string;
	itemName: (id: string) => string | undefined;
};

export type HistoryRow = {
	label: string;
	was: string | null;
	now: string | null;
	/** The values and their field, for a type that draws its own, such as a rating. */
	oldValue?: unknown;
	newValue?: unknown;
	prop?: JsonSchemaProperty;
	/** For a list or checklist, what changed in it, in place of the whole of each. */
	notes?: string[];
};

export type ToldEntry = { title: string; by: string; rows: HistoryRow[] };

/** A recorded value in words. */
export function historyValue(value: unknown): string {
	if (value === null || value === undefined || value === '') return 'empty';
	if (typeof value === 'boolean') return value ? 'Yes' : 'No';
	if (Array.isArray(value)) {
		if (value.some((entry) => typeof entry === 'object' && entry !== null)) {
			return `${value.length} ${value.length === 1 ? 'row' : 'rows'}`;
		}
		return value.length ? value.map(historyValue).join(', ') : 'empty';
	}
	if (typeof value === 'object') {
		const { amount, currency } = value as { amount?: unknown; currency?: unknown };
		if (amount !== undefined && currency !== undefined) return `${amount} ${currency}`;
		return Object.values(value).map(historyValue).join(' ');
	}
	return String(value);
}

/** The item at the other end of a connection entry. */
export function otherItem(entry: HistoryEntryResponse, itemId: string): string | undefined {
	return entry.item_ids.find((id) => id !== itemId) ?? entry.item_ids[0];
}

const CAUSES: Partial<Record<HistoryEntryResponse['cause'], string>> = {
	enrichment: 'from a source',
	import: 'by an import',
	bulk: 'in a bulk action',
	system: 'by the system'
};

function madeBy(
	entry: { actor_id: string; via_token: boolean; cause: string },
	me: string | null
): string {
	const who = entry.actor_id === me ? 'You' : 'Someone else';
	const how = [
		entry.via_token ? 'with an access token' : null,
		CAUSES[entry.cause as HistoryEntryResponse['cause']]
	];
	return [who, ...how.filter(Boolean)].join(', ');
}

const OWN_FIELDS: Record<string, string> = {
	reverse_label: 'Name from the other end',
	icon: 'Icon',
	colour: 'Colour',
	directional: 'Direction',
	holder: 'Holder',
	source_types: 'From item types',
	target_types: 'To item types',
	required: 'Required fields',
	name: 'Name',
	type: 'Item type',
	description: 'Description',
	tags: 'Tags',
	extra_schema: 'Fields of its own',
	filename: 'File name',
	cover: 'Cover'
};

type Tick = { text: string; done: boolean };

const isTicks = (value: unknown): value is Tick[] =>
	Array.isArray(value) &&
	value.every((row) => typeof row === 'object' && row !== null && 'text' in row && 'done' in row);

const isWords = (value: unknown): value is string[] =>
	Array.isArray(value) && value.every((entry) => typeof entry === 'string');

/** What changed within a list or checklist, or undefined for anything else. */
function listNotes(was: unknown, now: unknown): string[] | undefined {
	const before = was ?? [];
	const after = now ?? [];
	if (isWords(before) && isWords(after)) {
		return [
			...after.filter((entry) => !before.includes(entry)).map((entry) => `Added: ${entry}`),
			...before.filter((entry) => !after.includes(entry)).map((entry) => `Removed: ${entry}`)
		];
	}
	if (!isTicks(before) || !isTicks(after)) return undefined;
	const old = new Map(before.map((row) => [row.text, row.done]));
	const kept = new Set(after.map((row) => row.text));
	return [
		...after
			.filter((row) => old.has(row.text) && old.get(row.text) !== row.done)
			.map((row) => `${row.done ? 'Ticked' : 'Unticked'}: ${row.text}`),
		...after.filter((row) => !old.has(row.text)).map((row) => `Added: ${row.text}`),
		...before.filter((row) => !kept.has(row.text)).map((row) => `Removed: ${row.text}`)
	];
}

/**
 * Whether a recorded value has the shape its field holds now. A field's type can change after a
 * value was recorded, and one of another shape is worded as stored, not read as the new type.
 */
export function fitsField(value: unknown, prop: JsonSchemaProperty): boolean {
	if (value === null || value === undefined || value === '') return false;
	if (Array.isArray(value)) return prop.type === 'array';
	return typeof value === prop.type;
}

function worded(value: unknown, prop: JsonSchemaProperty | undefined): string {
	const own =
		prop && fitsField(value, prop) ? descriptorForProp(prop)?.formatText?.(value, prop) : undefined;
	return own || historyValue(value);
}

function rows(entry: HistoryEntryResponse, context: HistoryContext): HistoryRow[] {
	return Object.entries(entry.changes)
		.filter(([key]) => !(entry.subject_kind === 'connection' && key === 'type'))
		.map(([key, change]) => {
			const field = key.startsWith('attributes.') ? key.slice('attributes.'.length) : null;
			const label = field === null ? (OWN_FIELDS[key] ?? key) : context.fieldLabel(field);
			const prop = field === null ? undefined : context.fieldProp?.(field);
			// A field's definition is not worth spelling out; that it changed is.
			if (key === 'extra_schema') return { label, was: null, now: null };
			const either = change.new ?? change.old;
			const notes = Array.isArray(either) ? listNotes(change.old, change.new) : undefined;
			if (notes?.length) return { label, was: null, now: null, notes };
			return {
				label,
				was: 'old' in change ? worded(change.old, prop) : null,
				now: 'new' in change ? worded(change.new, prop) : null,
				oldValue: change.old,
				newValue: change.new,
				prop
			};
		});
}

const ITEM_TITLES: Partial<Record<HistoryEntryResponse['action'], string>> = {
	created: 'Created',
	updated: 'Changed',
	deleted: 'Deleted',
	restored: 'Restored'
};

function connectionTitle(entry: HistoryEntryResponse, context: HistoryContext): string {
	const other = otherItem(entry, context.itemId);
	const name = (other && context.itemName(other)) || 'another item';
	const type = entry.changes.type;
	const slug = (type?.new ?? type?.old) as string | undefined;
	// The entry lists the start of the connection first.
	const relationship = slug
		? context.relationshipLabel(slug, entry.item_ids[0] === context.itemId)
		: null;
	if (entry.action === 'updated') return `Connection changed with ${name}`;
	const verb = entry.action === 'removed' ? 'Disconnected' : 'Connected';
	return relationship ? `${verb}: ${relationship} ${name}` : `${verb}: ${name}`;
}

/** A picture or file's entry, worded from what it kept of the file. */
function mediaTitle(entry: HistoryEntryResponse): string {
	const { filename, content_type: type, cover } = entry.changes;
	const name = String(filename?.new ?? filename?.old ?? 'a file');
	const kind = String(type?.new ?? type?.old ?? '').startsWith('image/') ? 'Photo' : 'File';
	if (entry.action === 'added') return `${kind} added: ${name}`;
	if (entry.action === 'removed') return `${kind} removed: ${name}`;
	if (filename && 'old' in filename && 'new' in filename) {
		return `File renamed: ${String(filename.old)} to ${String(filename.new)}`;
	}
	if (cover) return cover.new ? 'Made the cover' : 'No longer the cover';
	return `File changed: ${name}`;
}

/** An item's match to a source, worded by the source it names where the entry says. */
function linkTitle(entry: HistoryEntryResponse): string {
	const named = entry.changes.provider;
	const source = named ? String(named.new ?? named.old) : null;
	if (entry.action === 'added') return source ? `Matched to ${source}` : 'Matched to a source';
	if (entry.action === 'removed') return source ? `Unmatched from ${source}` : 'Unmatched';
	return 'Match to a source updated';
}

/** What an item's changed field is called, for saying which an undo left alone. */
export function fieldName(
	key: string,
	fieldLabel: (key: string) => string,
	names: Record<string, string> = {}
): string {
	if (key in names) return names[key];
	if (key.startsWith('attributes.')) return fieldLabel(key.slice('attributes.'.length));
	// A type's own field, or one of its settings, is named by its key.
	if (key.startsWith('fields.')) return `Field ${key.slice('fields.'.length)}`;
	if (key.startsWith('settings.')) return `Setting ${key.slice('settings.'.length)}`;
	return OWN_FIELDS[key] ?? key;
}

export type Reversal =
	| 'taken_away'
	| 'brought_back'
	| 'file_taken_off'
	| 'file_put_back'
	| 'link_taken_off'
	| 'link_put_back';

/** What an undo of a change to a match to a source did; its values are not worth naming. */
export function linkUndoSummary(
	restored: string[],
	skipped: { field: string; reason: string }[]
): { title: string; description?: string } {
	if (restored.length) return { title: 'Match put back' };
	return skipped.length
		? {
				title: 'Nothing was put back',
				description: 'The match has changed since, so it was left as it is.'
			}
		: { title: 'Nothing was put back' };
}

/** What an undo did, in a sentence for a toast. */
export function undoSummary(
	restored: string[],
	skipped: { field: string; reason: string }[],
	fieldLabel: (key: string) => string,
	reversed: Reversal | null = null,
	names: Record<string, string> = {}
): { title: string; description?: string } {
	if (reversed) {
		const titles = {
			taken_away: 'Connection taken away',
			brought_back: 'Connection brought back',
			file_taken_off: 'File taken off the item',
			file_put_back: 'File put back on the item',
			link_taken_off: 'Match to the source removed',
			link_put_back: 'Match to the source put back'
		};
		return { title: titles[reversed] };
	}
	const named = (keys: string[]) => keys.map((key) => fieldName(key, fieldLabel, names)).join(', ');
	const changed = skipped.filter((item) => item.reason === 'changed_since').map((i) => i.field);
	const refused = skipped.filter((item) => item.reason !== 'changed_since').map((i) => i.field);
	const left = [
		changed.length ? `${named(changed)} changed again since, so left as it is` : null,
		refused.length ? `${named(refused)} could not be put back` : null
	].filter((part) => part !== null);
	const title = restored.length ? `Put back: ${named(restored)}` : 'Nothing was put back';
	return left.length ? { title, description: `${left.join('; ')}.` } : { title };
}

/** What undoing a whole bulk action did, in a sentence for a toast. */
export function undoRunSummary(
	items: { restored: string[]; reversed: boolean; skipped: unknown[] }[]
): { title: string; description?: string } {
	const done = items.filter((item) => item.restored.length > 0 || item.reversed).length;
	const left = items.length - done;
	const things = (count: number) => `${count} ${count === 1 ? 'item' : 'items'}`;
	const title = done ? `Put back ${things(done)}` : 'Nothing was put back';
	return left
		? {
				title,
				description: `${things(left)} left as ${left === 1 ? 'it is' : 'they are'}: changed again since, or not possible to put back.`
			}
		: { title };
}

/** One entry as the history lists it. */
export function describeEntry(entry: HistoryEntryResponse, context: HistoryContext): ToldEntry {
	const connection = entry.subject_kind === 'connection';
	if (entry.subject_kind === 'media') {
		const told = mediaTitle(entry);
		return {
			title: entry.undoes ? `Put an earlier change back: ${told}` : told,
			by: madeBy(entry, context.me),
			rows: []
		};
	}
	if (entry.subject_kind === 'enrichment_link') {
		return { title: linkTitle(entry), by: madeBy(entry, context.me), rows: [] };
	}
	const title = entry.undoes
		? 'Put an earlier change back'
		: connection
			? connectionTitle(entry, context)
			: (ITEM_TITLES[entry.action] ?? 'Changed');
	return {
		title,
		by: madeBy(entry, context.me),
		// Everything is new when something is made or removed, so only a change lists values.
		rows: entry.action === 'updated' ? rows(entry, context) : []
	};
}

const TYPE_FIELDS: Record<string, string> = {
	slug: 'Slug',
	label: 'Name',
	reverse_label: 'Name from the other end',
	description: 'Description',
	icon: 'Icon',
	colour: 'Colour',
	parent: 'Parent type',
	directional: 'Has a direction',
	holder: 'Holds the other',
	source_types: 'Starts at',
	target_types: 'Points to',
	required: 'Required fields'
};

type Definition = Record<string, unknown>;

const isDefinition = (value: unknown): value is Definition =>
	typeof value === 'object' && value !== null && !Array.isArray(value);

/** What differs between a field's two definitions, one note each. */
function definitionNotes(was: Definition, now: Definition): string[] {
	return [...new Set([...Object.keys(was), ...Object.keys(now)])]
		.filter((key) => JSON.stringify(was[key]) !== JSON.stringify(now[key]))
		.map((key) => {
			const [before, after] = [was[key], now[key]];
			const plain = (value: unknown) => typeof value !== 'object' || value === null;
			return plain(before) && plain(after)
				? `${key}: ${historyValue(before)} to ${historyValue(after)}`
				: `${key} changed`;
		});
}

function fieldRow(key: string, change: HistoryEntryResponse['changes'][string]): HistoryRow {
	const was = isDefinition(change.old) ? change.old : undefined;
	const now = isDefinition(change.new) ? change.new : undefined;
	const name = String(now?.title ?? was?.title ?? key);
	const label = `Field ${name}`;
	if (!was) return { label, was: null, now: null, notes: ['Added'] };
	if (!now) return { label, was: null, now: null, notes: ['Removed'] };
	return { label, was: null, now: null, notes: definitionNotes(was, now) };
}

function typeRows(entry: HistoryEntryResponse): HistoryRow[] {
	return Object.entries(entry.changes).map(([key, change]) => {
		if (key.startsWith('fields.')) return fieldRow(key.slice('fields.'.length), change);
		const label = key.startsWith('settings.')
			? `Setting ${key.slice('settings.'.length)}`
			: (TYPE_FIELDS[key] ?? key);
		return {
			label,
			was: 'old' in change ? historyValue(change.old) : null,
			now: 'new' in change ? historyValue(change.new) : null
		};
	});
}

/** One entry of an item type's or connection type's history, in words. */
export function describeTypeEntry(
	entry: HistoryEntryResponse,
	context: { me: string | null; things: 'items' | 'connections' }
): ToldEntry {
	const by = madeBy(entry, context.me);
	switch (entry.action) {
		case 'created':
			return { title: 'Created', by, rows: [] };
		case 'deleted':
			return { title: 'Deleted', by, rows: [] };
		case 'purged': {
			const key = String(entry.changes.purged?.new ?? 'a field');
			return {
				title: `Values of ${key} removed from every ${context.things.slice(0, -1)}`,
				by,
				rows: []
			};
		}
		default:
			return {
				title: entry.undoes ? 'Put an earlier change back' : 'Changed',
				by,
				rows: typeRows(entry)
			};
	}
}

const COLLECTION_FIELDS: Record<string, string> = {
	name: 'Name',
	description: 'Description',
	slug: 'Link name',
	summary: 'Totals shown'
};

/** What an undo names, for a collection's toast. */
export const COLLECTION_UNDO_NAMES: Record<string, string> = {
	...COLLECTION_FIELDS,
	definition: 'Conditions',
	item_ids: 'Items'
};

const itemsPhrase = (count: unknown) => {
	const n = typeof count === 'number' ? count : 0;
	return `${n} ${n === 1 ? 'item' : 'items'}`;
};

/** One entry of a collection's history, in words. */
export function describeCollectionEntry(
	entry: CollectionHistoryEntryResponse,
	context: { me: string | null }
): ToldEntry {
	const by = madeBy(entry, context.me);
	switch (entry.action) {
		case 'created':
			return { title: 'Created', by, rows: [] };
		case 'deleted':
			return { title: 'Deleted', by, rows: [] };
		case 'restored':
			return { title: 'Restored', by, rows: [] };
		case 'items_added':
			return {
				title: `${entry.undoes ? 'Put back' : 'Added'} ${itemsPhrase(entry.changes.count?.new)}`,
				by,
				rows: []
			};
		case 'items_removed':
			return {
				title: `${entry.undoes ? 'Took back' : 'Removed'} ${itemsPhrase(entry.changes.count?.old)}`,
				by,
				rows: []
			};
		default:
			return {
				title: entry.undoes ? 'Put an earlier change back' : 'Changed',
				by,
				rows: Object.entries(entry.changes).map(([key, change]) =>
					key === 'definition'
						? { label: 'Conditions', was: null, now: null, notes: ['Changed'] }
						: {
								label: COLLECTION_FIELDS[key] ?? key,
								was: 'old' in change ? historyValue(change.old) : null,
								now: 'new' in change ? historyValue(change.new) : null
							}
				)
			};
	}
}

/** One entry of the instance's or a person's settings history, in words. */
export function describeSettingsEntry(
	entry: SettingsHistoryEntryResponse,
	context: { me: string | null; title: (key: string) => string }
): ToldEntry {
	return {
		title: entry.action === 'reset' ? 'Back to the default' : 'Changed',
		by: madeBy(entry, context.me),
		rows: Object.entries(entry.changes).map(([key, change]) => ({
			label: context.title(key),
			was: 'old' in change ? historyValue(change.old) : 'the default',
			// A reset has no new value: the default applies again.
			now: 'new' in change ? historyValue(change.new) : 'the default'
		}))
	};
}

const PRESET_FIELDS: Record<string, string> = {
	kind: 'Kind',
	label: 'Label',
	description: 'Description',
	version: 'Version'
};

/** What an undo names, for a saved field's toast. */
export const PRESET_UNDO_NAMES: Record<string, string> = {
	...PRESET_FIELDS,
	definition: 'Contents'
};

/** One entry of a saved field's, group's or list's history, in words. */
export function describePresetEntry(
	entry: PresetHistoryEntryResponse,
	context: { me: string | null }
): ToldEntry {
	const by = madeBy(entry, context.me);
	if (entry.action === 'created') {
		return { title: entry.cause === 'import' ? 'Imported' : 'Created', by, rows: [] };
	}
	if (entry.action === 'deleted') return { title: 'Deleted', by, rows: [] };
	return {
		title: entry.undoes ? 'Put an earlier change back' : 'Changed',
		by,
		rows: Object.entries(entry.changes).map(([key, change]) =>
			key === 'definition'
				? { label: 'Contents', was: null, now: null, notes: ['Changed'] }
				: {
						label: PRESET_FIELDS[key] ?? key,
						was: 'old' in change ? historyValue(change.old) : null,
						now: 'new' in change ? historyValue(change.new) : null
					}
		)
	};
}
