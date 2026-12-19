/** Which saved type the schema editor is editing, for extras that need to query usage. */
export type SchemaTypeContext = {
	readonly typeId: string | undefined;
	readonly kind: 'node' | 'edge';
	/** The type's fields as the editor holds them now, for a formula to read. */
	readonly fields: readonly {
		key: string;
		label: string;
		kind: string;
		config?: Record<string, unknown>;
	}[];
};

export const SCHEMA_TYPE_CONTEXT = Symbol('schema-type');
