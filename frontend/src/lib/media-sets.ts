import { isSectionItem, normalise } from '$lib/layout';
import { readPropMeta } from '$lib/prop-meta';
import { readSchemaMeta } from '$lib/schema-meta';

// The sets an item's media is kept in (#1206). A set is a media field of the item's type; a file
// names it by the field's key, and a file with no key, or one the type no longer has, is in the
// default set, so a type losing a set never hides or deletes its files.

/** What a set takes: any file, or one kind of file. */
export type SetKind = 'any' | 'images' | 'video' | 'audio' | 'documents';

export type FileKind = Exclude<SetKind, 'any'> | 'other';

export type MediaSet = {
	key: string;
	label: string;
	/** What it takes: any file, or pictures, video, audio or documents only. */
	accepts: SetKind;
	/** The most files it holds, or null for no limit. */
	max: number | null;
	/** Whether a picture in the set may be the item's cover. */
	canBeCover: boolean;
};

/** The set every item has: files with no set, or one that has gone. */
export const DEFAULT_SET = { label: 'Photos' } as const;

const SET_KINDS: readonly SetKind[] = ['any', 'images', 'video', 'audio', 'documents'];

function setKindOf(value: unknown): SetKind {
	return SET_KINDS.find((kind) => kind === value) ?? 'any';
}

/** A limit is a whole number above zero, written as text by the editor; anything else is none. */
function limitOf(value: unknown): number | null {
	const number = typeof value === 'number' ? value : Number(value);
	return Number.isInteger(number) && number > 0 ? number : null;
}

type SchemaLike =
	{ properties?: Record<string, unknown>; [member: string]: unknown } | null | undefined;

/** The sets a type defines, in the type's field layout, leaving out archived ones. */
export function mediaSetsOf(schema: SchemaLike): MediaSet[] {
	const properties = schema?.properties ?? {};
	// Stored objects lose their key order, so the layout says where each field goes.
	const layout = normalise(readSchemaMeta(schema ?? {}).layout, properties);
	const keys = layout.flatMap((item) =>
		(isSectionItem(item) ? item.items : [item]).map((i) => i.key)
	);
	return keys.flatMap((key) => {
		const prop = properties[key] as object;
		const meta = readPropMeta(prop);
		if (meta.kind !== 'media') return [];
		const title = (prop as { title?: unknown }).title;
		return [
			{
				key,
				label: typeof title === 'string' && title ? title : key,
				accepts: setKindOf(meta.display),
				max: limitOf(meta.max),
				canBeCover: meta.cover !== 'no'
			}
		];
	});
}

/** The set a file's key names, or null for the default set. */
export function setFor(sets: readonly MediaSet[], key: string | null | undefined): MediaSet | null {
	return sets.find((set) => set.key === key) ?? null;
}

/** The key to keep for a file: its set's key, or null where the set has gone. */
export function setKeyFor(
	sets: readonly MediaSet[],
	key: string | null | undefined
): string | null {
	return setFor(sets, key)?.key ?? null;
}

export type SetGroup<T> = { set: MediaSet | null; files: T[] };

/**
 * Sort files into the type's sets: the default set first, then each set in order, even when empty
 * so every one can be added to. A file whose set the type no longer has stays in the default set.
 */
export function groupBySet<T extends { field_key?: string | null }>(
	sets: readonly MediaSet[],
	files: readonly T[]
): SetGroup<T>[] {
	const groups: SetGroup<T>[] = [
		{ set: null, files: [] },
		...sets.map((set) => ({ set, files: [] as T[] }))
	];
	for (const file of files) {
		const group = groups.find((g) => g.set !== null && g.set.key === file.field_key) ?? groups[0];
		group.files.push(file);
	}
	return groups;
}

const DOCUMENT_TYPES = [
	'application/pdf',
	'application/msword',
	'application/rtf',
	'application/vnd.ms-',
	'application/vnd.openxmlformats-officedocument.',
	'application/vnd.oasis.opendocument.'
];

/** Which kind of file a media type is: a picture, video, audio, a document, or something else. */
export function fileKind(contentType: string): FileKind {
	if (contentType.startsWith('image/')) return 'images';
	if (contentType.startsWith('video/')) return 'video';
	if (contentType.startsWith('audio/')) return 'audio';
	if (contentType.startsWith('text/') || DOCUMENT_TYPES.some((t) => contentType.startsWith(t))) {
		return 'documents';
	}
	return 'other';
}

/** Whether a set takes a file of this media type. */
export function acceptsFile(set: MediaSet | null, contentType: string): boolean {
	return !set || set.accepts === 'any' || fileKind(contentType) === set.accepts;
}

const WORDS: Record<SetKind, string> = {
	any: 'any files',
	images: 'pictures',
	video: 'videos',
	audio: 'audio files',
	documents: 'documents'
};

/** What a set takes, for a message: "pictures", "videos", "any files". */
export function takesWords(set: MediaSet | null): string {
	return WORDS[set?.accepts ?? 'any'];
}

/** The `accept` for the set's file chooser, or undefined when any file will do. */
export function acceptAttribute(set: MediaSet | null): string | undefined {
	switch (set?.accepts) {
		case 'images':
			return 'image/*';
		case 'video':
			return 'video/*';
		case 'audio':
			return 'audio/*';
		case 'documents':
			return 'application/pdf,text/*,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.odt,.ods,.odp,.rtf';
		default:
			return undefined;
	}
}

/** How many more files a set can hold: unlimited for the default set or one with no limit. */
export function roomIn(set: MediaSet | null, count: number): number {
	return set?.max == null ? Infinity : Math.max(set.max - count, 0);
}

/** Whether a picture in this set may be the item's cover. The default set always may. */
export function coverAllowed(set: MediaSet | null): boolean {
	return set?.canBeCover ?? true;
}

export type Destination = { key: string | null; label: string };

/** Where a file can be moved: every other set that takes it, and the default set from any set. */
export function destinations(
	sets: readonly MediaSet[],
	file: { content_type: string; field_key?: string | null },
	counts: Readonly<Record<string, number>> = {}
): Destination[] {
	if (sets.length === 0) return [];
	const current = setKeyFor(sets, file.field_key);
	const options: Destination[] = [
		{ key: null, label: DEFAULT_SET.label },
		...sets
			.filter((set) => acceptsFile(set, file.content_type) && roomIn(set, counts[set.key] ?? 0) > 0)
			.map((set) => ({ key: set.key, label: set.label }))
	];
	return options.filter((option) => option.key !== current);
}
