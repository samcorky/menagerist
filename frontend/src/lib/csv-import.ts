import type {
	ColumnMappingEntry,
	ConnectionColumnEntry,
	ConnectionEnd,
	CsvEncoding,
	DayMonthOrder,
	ExtraFieldKind,
	ItemImportFieldResponse,
	ImportOptionsBody,
	ItemImportInspectionResponse,
	MappingFitResponse,
	MappingSettingsEntry,
	MappingSettingsResponse,
	NameLookup
} from '$lib/api/client';
import { generateFieldKey } from '$lib/field-key';
import type { ImportPlan } from '$lib/import-plan';

/** Where a column goes: a built-in, a field's key, `$cover`, `$files`, or nowhere. */
export type Target = string | null;

/** A column kept as each item's own field: its name and kind. The key is made when sending. */
export interface KeptDetail {
	title: string;
	kind: ExtraFieldKind;
	/** The key of a detail the type's items already have, which this one joins. */
	key?: string;
}

/** How a column connects each row's item to another item it names. */
export interface ConnectSettings {
	/** The connection type's slug; null until chosen. */
	relationship_type: string | null;
	/** The other item's type; null until chosen. */
	item_type: string | null;
	row_end: ConnectionEnd;
	on_missing: NameLookup;
}

export interface ColumnChoice {
	column: string;
	target: Target;
	/** Set when the column is kept as an extra detail; `target` is then null. */
	extra?: KeptDetail;
	/** Set when the column names another item each row connects to; `target` is then null. */
	connect?: ConnectSettings;
}

/** The select value that keeps a column as an extra detail. */
export const KEEP = '__keep__';
/** The select value that connects each row to the item a column names. */
export const CONNECT = '__connect__';
/** An import connects at most this many columns, as the server allows. */
export const MAX_CONNECTED = 5;
/** An item can have at most this many extra details (design §16b). */
export const MAX_KEPT = 50;
/** The kinds a kept column can be, in the order they are offered. */
export const KEPT_KINDS: ExtraFieldKind[] = [
	'text',
	'number',
	'boolean',
	'date',
	'partialdate',
	'choice'
];

/** Every item has these, whatever its type. */
export const BUILT_IN_TARGETS: { value: 'name' | 'description' | 'tags'; label: string }[] = [
	{ value: 'name', label: 'Name' },
	{ value: 'description', label: 'Description' },
	{ value: 'tags', label: 'Tags' }
];

/** What a column of file names can fill on any item, when a zip came with the CSV. */
export const PICTURE_TARGETS = [
	{ value: '$cover', label: 'Cover picture' },
	{ value: '$files', label: 'Pictures and files' }
];

/** The targets that take file names: a cover, loose files, or one of the type's picture fields. */
export function pictureTargets(fields: ItemImportFieldResponse[]): string[] {
	return [
		...PICTURE_TARGETS.map((t) => t.value),
		...fields.filter((f) => f.kind === 'media').map((f) => f.key)
	];
}

export interface TargetOption {
	value: string;
	label: string;
	disabled: boolean;
	/** Said after the label of one that cannot be chosen. */
	note?: string;
	/** Why it cannot be chosen. */
	hint?: string;
}

/**
 * What a column can be matched to: the built-ins, then the type's fields. A place can come from one
 * column ("51.5, -0.1") or from a latitude column and a longitude column, so it has three entries,
 * and a fourth, a column of addresses to look up, where address lookup is on. `withPictures` is
 * for a CSV that came in a zip.
 */
export function targetOptions(
	fields: ItemImportFieldResponse[],
	addressLookup = false,
	withPictures = false
): TargetOption[] {
	return [
		...BUILT_IN_TARGETS.map((t) => ({ value: t.value, label: t.label, disabled: false })),
		...(withPictures ? PICTURE_TARGETS.map((t) => ({ ...t, disabled: false })) : []),
		...fields.flatMap((f): TargetOption[] => {
			const base = {
				disabled: !f.importable,
				hint: f.importable ? undefined : (f.reason ?? undefined),
				note: f.importable
					? undefined
					: f.kind === 'media'
						? 'needs a zip with the files'
						: 'not supported yet'
			};
			if (f.kind !== 'location') return [{ value: f.key, label: f.title, ...base }];
			return [
				{ value: f.key, label: `${f.title} (latitude, longitude)`, ...base },
				{ value: `${f.key}.lat`, label: `${f.title}: latitude`, ...base },
				{ value: `${f.key}.lon`, label: `${f.title}: longitude`, ...base },
				...(addressLookup
					? [{ value: `${f.key}.address`, label: `${f.title}: address to look up`, ...base }]
					: [])
			];
		})
	];
}

/** Match a column to a target. A target belongs to one column, so any other column that had it loses it. */
export function assignTarget(
	choices: ColumnChoice[],
	column: string,
	target: Target
): ColumnChoice[] {
	return choices.map((choice) => {
		if (choice.column === column) return { column, target };
		if (target !== null && choice.target === target) return { ...choice, target: null };
		return choice;
	});
}

/** Keep a column as an extra detail, named after the column, instead of matching it. */
export function keepColumn(
	choices: ColumnChoice[],
	column: string,
	kind: ExtraFieldKind
): ColumnChoice[] {
	return choices.map((choice) =>
		choice.column === column ? { column, target: null, extra: { title: column, kind } } : choice
	);
}

function updateKept(
	choices: ColumnChoice[],
	column: string,
	change: Partial<KeptDetail>
): ColumnChoice[] {
	return choices.map((choice) => {
		if (choice.column !== column || !choice.extra) return choice;
		const extra: KeptDetail = { ...choice.extra, ...change };
		if (extra.key === undefined) delete extra.key;
		return { ...choice, extra };
	});
}

/** Rename a kept detail; with `joins`, it becomes that existing detail, key and kind. */
export const renameKept = (
	choices: ColumnChoice[],
	column: string,
	title: string,
	joins?: { key: string; kind: ExtraFieldKind }
) => updateKept(choices, column, joins ? { title, ...joins } : { title, key: undefined });

/** A different kind is a different field, so it no longer joins one. */
export const setKeptKind = (choices: ColumnChoice[], column: string, kind: ExtraFieldKind) =>
	updateKept(choices, column, { kind, key: undefined });

/** The extra details the items will get, in column order. */
export function keptDetails(choices: ColumnChoice[]): KeptDetail[] {
	return choices.flatMap((choice) =>
		choice.extra ? [{ title: choice.extra.title, kind: choice.extra.kind }] : []
	);
}

const NEW_CONNECTION: ConnectSettings = {
	relationship_type: null,
	item_type: null,
	row_end: 'source',
	on_missing: 'create'
};

/**
 * Connect each row to the item `column` names, or change how it connects. A column that is not
 * connected yet is refused once `MAX_CONNECTED` are, and `choices` come back as they were.
 */
export function connectColumn(
	choices: ColumnChoice[],
	column: string,
	settings: Partial<ConnectSettings> = {}
): ColumnChoice[] {
	const current = choices.find((c) => c.column === column)?.connect;
	if (!current && choices.filter((c) => c.connect).length >= MAX_CONNECTED) return choices;
	return choices.map((choice) =>
		choice.column === column
			? { column, target: null, connect: { ...NEW_CONNECTION, ...current, ...settings } }
			: choice
	);
}

/** Whether every connected column has its connection type and item type. */
export function connectionsReady(choices: ColumnChoice[]): boolean {
	return choices.every((c) => !c.connect || (c.connect.relationship_type && c.connect.item_type));
}

/** What the server takes for the connected columns that are ready. */
export function connectionEntries(choices: ColumnChoice[]): ConnectionColumnEntry[] {
	return choices.flatMap(({ column, connect }) =>
		connect?.relationship_type && connect.item_type
			? [
					{
						column,
						relationship_type: connect.relationship_type,
						item_type: connect.item_type,
						row_end: connect.row_end,
						on_missing: connect.on_missing
					}
				]
			: []
	);
}

/** "This row's item signed by the other item", and the other way round, from the type's label. */
export function rowEndOptions(relationship: {
	label: string;
	directional: boolean;
}): { value: ConnectionEnd; label: string }[] {
	const verb = relationship.label.charAt(0).toLowerCase() + relationship.label.slice(1);
	return [
		{ value: 'source', label: `This row's item ${verb} the other item` },
		{ value: 'target', label: `The other item ${verb} this row's item` }
	];
}

/** The items the connected columns name that going ahead would create. */
export function namedToCreate(plan: ImportPlan): string[] {
	// The import gives the items a column names `named-` refs and the rows `row-` refs.
	return plan.entities
		.filter((e) => e.kind === 'item' && e.action === 'create' && e.ref.startsWith('named-'))
		.map((e) => e.label);
}

/** An item cannot be made without a name. */
export function hasName(choices: ColumnChoice[]): boolean {
	return choices.some((choice) => choice.target === 'name');
}

export function choicesFrom(suggested: ColumnMappingEntry[]): ColumnChoice[] {
	return suggested.map((s) => ({ column: s.column, target: s.target ?? null }));
}

/**
 * What the server takes for the matching. Each kept detail gets a key from its name,
 * unique among the type's `fieldKeys`, the built-in targets and the other kept details.
 */
export function mappingEntries(choices: ColumnChoice[], fieldKeys: string[]): ColumnMappingEntry[] {
	const taken = new Set([...fieldKeys, ...BUILT_IN_TARGETS.map((t) => t.value)]);
	return choices.map(({ column, target, extra }) => {
		if (!extra) return { column, target };
		const key = extra.key ?? generateFieldKey(extra.title, taken);
		taken.add(key);
		return { column, target: null, extra: { key, title: extra.title.trim(), kind: extra.kind } };
	});
}

/**
 * The columns that can recognise rows imported before: the name, a field, or a kept detail.
 * `pictures` are the targets that take file names, which say nothing about which item it is.
 */
export function keyColumns(choices: ColumnChoice[], pictures: string[] = []): string[] {
	const never = ['description', 'tags', ...pictures];
	return choices
		.filter((c) => c.extra || (c.target !== null && !never.includes(c.target)))
		.map((c) => c.column);
}

/** The field the server recognises rows by, for the key `column`: what it fills or is kept as. */
export function keyFieldFor(
	choices: ColumnChoice[],
	fieldKeys: string[],
	column: string | null
): string | null {
	const entry = mappingEntries(choices, fieldKeys).find((e) => e.column === column);
	return entry?.extra?.key ?? entry?.target ?? null;
}

/** The name people know each field by, keyed as a plan's `changed` lists it. */
export function fieldTitles(
	choices: ColumnChoice[],
	fields: ItemImportFieldResponse[]
): Record<string, string> {
	const titles: Record<string, string> = Object.fromEntries(
		BUILT_IN_TARGETS.map((t) => [t.value, t.label])
	);
	for (const f of fields) titles[`attributes.${f.key}`] = f.title;
	for (const e of mappingEntries(
		choices,
		fields.map((f) => f.key)
	)) {
		if (e.extra) titles[`attributes.${e.extra.key}`] = e.extra.title;
	}
	return titles;
}

export interface DeletedRow {
	key: string;
	label: string;
	/** Whether it is to be created again. */
	restored: boolean;
}

/**
 * Rows and connections deleted after an earlier import, ticked when `restore` brings them back:
 * the plan marks one left out as `deleted`, and creates one brought back.
 */
export function deletedRows(plan: ImportPlan, restore: string[]): DeletedRow[] {
	return plan.entities.flatMap((e) => {
		const key = e.source_key;
		if (!key) return [];
		const restored = e.action === 'create' && restore.includes(key);
		return e.deleted || restored ? [{ key, label: e.label, restored }] : [];
	});
}

export interface NamesakeRow {
	ref: string;
	label: string;
	/** The item the person has with that name; null for one left out that no longer has one. */
	namesakeId: string | null;
	namesakeName: string;
	/** Whether the person chose not to add it. */
	leftOut: boolean;
}

/**
 * The rows that share a name with an item the person has, ticked when left out, in file order.
 * Every row left out is listed, even one whose namesake has gone since, so it can be put back.
 */
export function namesakeRows(plan: ImportPlan, leaveOut: string[]): NamesakeRow[] {
	return plan.entities.flatMap((e) => {
		if (e.kind !== 'item') return [];
		const leftOut = e.action === 'skip' && leaveOut.includes(e.ref);
		if (!leftOut && (e.action !== 'create' || !e.namesake_id)) return [];
		const namesakeId = e.namesake_id ?? null;
		const namesakeName = e.namesake_name ?? e.label;
		return [{ ref: e.ref, label: e.label, namesakeId, namesakeName, leftOut }];
	});
}

/** How many items going ahead would add. */
export function itemsToAdd(plan: ImportPlan): number {
	return plan.entities.filter((e) => e.kind === 'item' && e.action === 'create').length;
}

/** What importing a file Menagerist exported added. */
export function bundleAddedText(result: {
	items_added: number;
	connections_added: number;
	files_added?: number;
}): string {
	return result.items_added === 0 ? 'Imported the file' : addedText(result);
}

/** What is said of the files in the zip that no row names. */
export function unusedText(n: number): string {
	if (n === 0) return '';
	return n === 1
		? '1 other file in it is not named by any row, so it is left out.'
		: `${count(n)} other files in it are not named by any row, so they are left out.`;
}

/** What happens to the file names that cannot be used. */
export function pictureProblemsText(n: number): string {
	return n === 1
		? "1 file name can't be used. Its item is still added, without that file."
		: `${count(n)} file names can't be used. Their items are still added, without those files.`;
}

/** "1 picture or file", "214 pictures and files". */
export function filesText(n: number): string {
	return n === 1 ? '1 picture or file' : `${n.toLocaleString('en-GB')} pictures and files`;
}

/** The files the rows give the web addresses of, fetched only once the import runs. */
export function linksText(n: number): string {
	if (n === 0) return '';
	return n === 1
		? '1 picture or file is fetched from its web address when the import runs.'
		: `${n.toLocaleString('en-GB')} pictures and files are fetched from their web addresses when the import runs.`;
}

/**
 * The type to upload a zip or a JSON file as, or null for anything else, such as a CSV. A zip may be
 * an export or a CSV with its pictures; the server's answer to the upload says which.
 */
export function uploadType(file: { name: string; type: string }): string | null {
	if (/\.zip$/i.test(file.name)) return 'application/zip';
	if (/\.json$/i.test(file.name)) return 'application/json';
	if (/zip/.test(file.type)) return 'application/zip';
	return file.type === 'application/json' ? file.type : null;
}

/** How many items going ahead would bring up to date from the source. */
export function itemsToUpdate(plan: ImportPlan): number {
	return plan.entities.filter((e) => e.kind === 'item' && e.action === 'update').length;
}

function count(n: number): string {
	return n.toLocaleString('en-GB');
}

/** How many items going ahead would delete, because the person chose to. */
export function itemsToDelete(plan: ImportPlan): number {
	return plan.entities.filter((e) => e.kind === 'item' && e.action === 'delete').length;
}

/** "Add 1,204 items", "Update 3 items", "Add 2 items, update 3 and delete 1". */
export function confirmText(added: number, updated = 0, deleted = 0): string {
	const steps = [
		[added, 'add'],
		[updated, 'update'],
		[deleted, 'delete']
	].filter(([n]) => (n as number) > 0) as [number, string][];
	if (steps.length === 0) return 'Add 0 items';
	const words = steps.map(([n, verb], index) =>
		index === 0 ? `${verb} ${count(n)} ${n === 1 ? 'item' : 'items'}` : `${verb} ${count(n)}`
	);
	const text =
		words.length === 1 ? words[0] : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;
	return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The button of an import, which may change no item and still add connections or pictures. */
export function importText(plan: ImportPlan & { pictures?: { files: number } | null }): string {
	const counts = [itemsToAdd(plan), itemsToUpdate(plan), itemsToDelete(plan)] as const;
	if (counts.some((n) => n > 0)) return confirmText(...counts);
	const connections = plan.entities.filter(
		(e) => e.kind === 'connection' && e.action === 'create'
	).length;
	if (connections > 0) {
		return `Add ${count(connections)} ${connections === 1 ? 'connection' : 'connections'}`;
	}
	// The plan does not look at the items' own files, so there may be none.
	return plan.pictures?.files ? 'Add any new pictures and files' : confirmText(...counts);
}

/** "1,204 rows, 6 columns". */
export function rowsAndColumns(
	inspection: Pick<ItemImportInspectionResponse, 'row_count' | 'headers'>
): string {
	const rows = inspection.row_count;
	const columns = inspection.headers.length;
	return `${count(rows)} ${rows === 1 ? 'row' : 'rows'}, ${count(columns)} ${columns === 1 ? 'column' : 'columns'}`;
}

export const DATE_ORDERS: { value: DayMonthOrder; label: string }[] = [
	{ value: 'day_first', label: 'Day first (19/08/2019 is 19 August)' },
	{ value: 'month_first', label: 'Month first (08/19/2019 is 19 August)' }
];

const ENCODING_NAMES: Record<CsvEncoding, string> = {
	utf_8: 'UTF-8',
	utf_16: 'UTF-16',
	windows_1252: 'Windows-1252'
};

/** An encoding as people know it, for "Read as ...". */
export function encodingName(encoding: CsvEncoding): string {
	return ENCODING_NAMES[encoding];
}

/** What a finished import added, as the toast says it. */
export function addedText(result: {
	items_added: number;
	items_updated?: number;
	items_deleted?: number;
	connections_added: number;
	files_added?: number;
}): string {
	const files = result.files_added ?? 0;
	const count = (n: number, one: string, many: string) =>
		`${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`;
	const updated = result.items_updated ?? 0;
	const deleted = result.items_deleted ?? 0;
	const parts = [];
	if (result.items_added > 0) parts.push(count(result.items_added, 'item', 'items'));
	if (result.connections_added > 0) {
		parts.push(count(result.connections_added, 'connection', 'connections'));
	}
	const segments = [];
	if (parts.length > 0) segments.push(`added ${parts.join(' and ')}`);
	if (updated > 0) segments.push(`updated ${count(updated, 'item', 'items')}`);
	if (deleted > 0) segments.push(`deleted ${count(deleted, 'item', 'items')}`);
	if (files > 0) segments.push(`${segments.length > 0 ? 'with' : 'added'} ${filesText(files)}`);
	if (segments.length === 0) return 'There was nothing new to add';
	const text = segments.join(', ');
	return text.charAt(0).toUpperCase() + text.slice(1);
}

/** What a queued import is waiting for: `ahead` imports run before it. */
export function waitingText(ahead: number | null | undefined): string {
	if (!ahead) return 'Starting soon…';
	return ahead === 1
		? 'Waiting for 1 other import to finish first'
		: `Waiting for ${ahead.toLocaleString('en-GB')} other imports to finish first`;
}

/** What of a saved mapping the server said is gone, each kind named apart. */
export type GoneParts = Pick<
	MappingFitResponse,
	'gone_fields' | 'gone_details' | 'gone_connections'
>;

/**
 * The page's choices for the file's columns from a saved mapping. A column it does not name is not
 * imported, and a column whose field, kept detail or connection type is gone is left for the person
 * to match again.
 */
export function choicesFromSaved(
	headers: string[],
	settings: MappingSettingsResponse,
	gone: GoneParts
): ColumnChoice[] {
	return headers.map((column) => {
		const connect = settings.connections.find((c) => c.column === column);
		if (connect && !gone.gone_connections.includes(connect.relationship_type)) {
			const { relationship_type, item_type, row_end, on_missing } = connect;
			return {
				column,
				target: null,
				connect: { relationship_type, item_type, row_end, on_missing }
			};
		}
		const entry = settings.mapping.find((e) => e.column === column);
		const extra = entry?.extra;
		if (extra && !gone.gone_details.includes(extra.title)) {
			return {
				column,
				target: null,
				extra: { title: extra.title, kind: extra.kind, key: extra.key }
			};
		}
		const target = entry?.target ?? null;
		return {
			column,
			target: target !== null && !gone.gone_fields.includes(target) ? target : null
		};
	});
}

/** The column a saved key reads, if the choices still fill or keep it. */
export function savedKeyColumn(choices: ColumnChoice[], keyField: string | null): string | null {
	if (keyField === null) return null;
	const found = choices.find((c) =>
		c.extra ? c.extra.key === keyField : !c.connect && c.target === keyField
	);
	return found?.column ?? null;
}

/** What saving the page's choices keeps: what stays the same from one export to the next. */
export function savedSettings(options: ImportOptionsBody): MappingSettingsEntry {
	return {
		// A column not imported is left out, so a later file without it still fits.
		mapping: options.mapping.filter((m) => m.target !== null || m.extra),
		connections: options.connections ?? [],
		list_separator: options.list_separator ?? ',',
		day_month_order: options.day_month_order ?? 'day_first',
		key_field: options.key_field ?? null
	};
}

/** What of a saved mapping a file cannot use, one sentence each. */
export function fitProblems(fit: MappingFitResponse): string[] {
	const problems: string[] = [];
	const list = (names: string[]) => names.map((name) => `“${name}”`).join(', ');
	if (fit.missing_columns.length > 0) {
		const one = fit.missing_columns.length === 1;
		problems.push(`This file has no ${list(fit.missing_columns)} column${one ? '' : 's'}.`);
	}
	const gone = [...fit.gone_fields, ...fit.gone_details, ...fit.gone_connections];
	if (gone.length > 0) {
		problems.push(`Gone since it was saved: ${list(gone)}. Match those columns again.`);
	}
	if (fit.key_missing) {
		problems.push(
			'Its column for recognising rows already imported cannot be read, so choose one again.'
		);
	}
	return problems;
}
