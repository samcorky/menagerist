import type { AreaValue, BoxValue, NearValue } from './place';

export type Operand =
	| string
	| number
	| boolean
	| { rel: string }
	| { ref: string }
	| { value: number; currency: string }
	| NearValue
	| BoxValue
	| AreaValue;

export type Value = Operand | Operand[];

export type Condition =
	| { kind: 'text'; q: string; connections?: boolean }
	| TypeCondition
	| { kind: 'favourite'; value: boolean }
	| { kind: 'tag'; mode: 'any' | 'all' | 'none'; tags: string[] }
	| { kind: 'date'; on: 'created' | 'updated' | 'edited'; op: string; value: Value }
	| DescriptionCondition
	| NameCondition
	| MediaCondition
	| SourcePictureCondition
	| SourceLinkCondition
	| RequiredCondition
	| CollectionCondition
	| ConnectionCondition
	| FieldCondition;

/** `~` needs a value (1 to 200 characters); `empty` and `not_empty` take none. */
export type DescriptionCondition = {
	kind: 'description';
	op: '~' | 'empty' | 'not_empty';
	value?: string;
};
/** Both operators need a value (1 to 200 characters). */
export type NameCondition = { kind: 'name'; op: '~' | '='; value: string };
/**
 * Whether the item has media; `type` narrows it to images or documents, and `field` to one set of
 * its media (the key of a media field). With neither it counts any media.
 */
export type MediaCondition = {
	kind: 'media';
	mode: 'has' | 'none';
	type?: MediaType;
	field?: string;
	/** True: only the item's cover; false: only the files that are not the cover. */
	cover?: boolean;
};
/**
 * Whether a source has offered the item a picture, the one shown live on its card when it has
 * no cover of its own. It says nothing of the person's own files.
 */
export type SourcePictureCondition = { kind: 'source_picture'; mode: 'has' | 'none' };
/**
 * Whether the item lacks a value for a field its item type marks as required. Required is a
 * completeness signal, so nothing stopped it being saved without.
 */
export type RequiredCondition = { kind: 'required'; mode: 'missing' };
/**
 * Whether the item is linked to an outside source's record. With no `in` any source counts;
 * `every` asks for every source its item type uses, and cannot go with `in`.
 */
export type SourceLinkCondition = {
	kind: 'source_link';
	mode: 'has' | 'none';
	in?: string[];
	every?: true;
};
/**
 * One of (`any`, the default) or none of (`none`) the types in `in`, 1 to 50 slugs. With no
 * `in` it means every type: `any` has an item type and `none` has no item type. With some,
 * `none` also takes an item that has no type.
 */
export type TypeCondition = { kind: 'type'; mode?: 'any' | 'none'; in?: string[] };
/**
 * In (`any`) or in none of (`none`) 1 to 50 collections, by id. With no `in` it means every
 * collection of the person's own: `any` is in a collection and `none` is in no collection.
 */
export type CollectionCondition = { kind: 'collection'; mode: 'any' | 'none'; in?: string[] };
/**
 * Has (`exists`), lacks (`none`) or is linked to a given item (`to`). `direction` is `any`
 * when absent; `out` means this item is the source. `exists` and `none` take no `item`,
 * `to` needs one and takes no `where`. `where` filters the linked item and cannot hold
 * another connection.
 */
export const MAX_CONNECTION_DEPTH = 25;
export const MAX_CONNECTION_COUNT = 1000;

/**
 * `depth` follows the relationship that many steps (1 to 25, default 1) and needs a named
 * relationship with a direction of `out` or `in`.
 */
export type ConnectionCondition = {
	kind: 'connection';
	mode: 'exists' | 'none' | 'to';
	relationship?: string;
	direction?: 'out' | 'in' | 'any';
	depth?: number;
	item?: string;
	where?: Group;
	/** Conditions on the connection's own fields; each names `relationship` as its type. */
	details?: Group;
	/**
	 * How many of the connections that match: `count_op` (default at least) compares them with
	 * `count` (0 to 1000). With `same`, some one linked item has to be connected that many times.
	 * Not for `none`, nor over several steps; `same` needs a count of 1 or more and no `to` item.
	 */
	count?: number;
	count_op?: 'gte' | 'lte' | 'eq';
	same?: boolean;
};
export type MediaType = 'image' | 'document';

/**
 * Names exactly one of an item type (`type`), a field kind on any item (`field_kind`) or a
 * saved field (`origin`, every type field copied from it, with no `key`). Only a `type`
 * condition may compare with another field (`ref`).
 */
export type FieldCondition = {
	kind: 'field';
	type?: string;
	field_kind?: string;
	origin?: string;
	key?: string;
	sub_key?: string;
	op: string;
	value?: Value;
};

export type GroupOp = 'and' | 'or' | 'not';
export type Group = { op: GroupOp; children: (Group | Condition)[] };
export type Node = Group | Condition;

export type SortKey = {
	by:
		| 'name'
		| 'created'
		| 'updated'
		| 'edited'
		| 'field'
		| 'connection_field'
		| 'linked_field'
		| 'distance'
		| 'relevance';
	dir?: 'asc' | 'desc';
	/**
	 * The item type `field`, `distance` and `linked_field` name, or the connection type
	 * `connection_field` names: its connections at either end, the earliest value first when
	 * ascending and the latest first when descending.
	 */
	type?: string;
	key?: string;
	/** The connection type whose far items `linked_field` reads `type`'s field `key` of. */
	relationship?: string;
	/** Where `distance` measures from; missing only while the row is being filled in. */
	lat?: number;
	lon?: number;
	/** What `relevance` ranks the match of: the best match for it comes first. */
	q?: string;
};

export type Query = { v: 1; where: Group | null; sort: SortKey[] };

/**
 * Child indexes from the root group down. `[]` is the root. `FAR_END` steps from a
 * connection condition into its `where` group (the filter on the linked item).
 */
export type Path = number[];
export const FAR_END = -1;

/** Limits the server enforces (backend graph/domain/query.py). */
export const MAX_DEPTH = 4;
export const MAX_CONDITIONS = 50;
export const MAX_SORT_KEYS = 3;
export const MAX_TEXT_LENGTH = 200;
export const MAX_LIST_LENGTH = 50;
/** Collections one condition may name (the server's list limit). */
export const MAX_COLLECTION_IDS = MAX_LIST_LENGTH;

export function isGroup(node: Node): node is Group {
	return !('kind' in node);
}
