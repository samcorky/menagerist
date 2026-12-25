import { precisionOf } from '$lib/field-types/location/format';
import { readPropMeta } from '$lib/prop-meta';
import { generateFieldKey } from '$lib/field-key';
import { readPages } from '$lib/paging';
import type { UnitEntry } from '$lib/field-types/quantity/unit-list';
import type { AttributesSchema, JsonSchemaProperty } from '$lib/schema-types';
import { withPropMeta } from '$lib/schema-meta';
import { networkAwareError } from '$lib/api/errors';
import {
	exportBundle,
	exportBundleArchive,
	listPresets,
	type BundleFileResponse,
	type ExportBundleBody,
	type PresetResponse
} from '$lib/api/client';

/** The `menagerist-bundle` file format: saved fields, lists and groups, and item types. */
export const BUNDLE_FORMAT = 'menagerist-bundle';

/** A bundle file of presets, as exported and as read back for import. */
export type PresetBundle = BundleFileResponse;

const PAGE_SIZE = 50;

/** Whether a preset's options can be edited here: only choice lists have options. */
export function canEditOptions(preset: PresetResponse): boolean {
	return preset.kind === 'choice_list';
}

/** Read every live preset of every kind, following the Link header's next cursor. */
export async function fetchAllPresets(): Promise<PresetResponse[]> {
	const { rows, ok } = await readPages<PresetResponse>((after) =>
		listPresets({ query: { after, limit: PAGE_SIZE } })
	);
	if (!ok) throw new Error('Could not list presets');
	return rows;
}

/** Export the given presets as one bundle file. Each preset's ref is its id. */
export async function exportPresetBundle(presets: PresetResponse[]): Promise<PresetBundle> {
	const result = await exportBundle({ body: { preset_ids: presets.map((p) => p.id) } });
	if (result.error || !result.data) throw result.error ?? new Error('Could not export presets');
	return result.data;
}

/** Export item types, with the saved lists their fields use, as one bundle file. */
export async function exportTypeBundle(typeIds: string[]): Promise<PresetBundle> {
	const result = await exportBundle({ body: { item_type_ids: typeIds } });
	if (result.error || !result.data) throw result.error ?? new Error('Could not export the type');
	return result.data;
}

/** Export one connection type, with the saved lists its fields use, as a bundle file. */
export async function exportConnectionTypeBundle(typeId: string): Promise<PresetBundle> {
	const result = await exportBundle({ body: { relationship_type_ids: [typeId] } });
	if (result.error || !result.data) throw result.error ?? new Error('Could not export the type');
	return result.data;
}

/** What to export and what to call the file, without its ending. */
export interface ExportRequest {
	body: ExportBundleBody;
	name: string;
}

/** Export items or collections as a file without their pictures. */
export async function exportFile(body: ExportBundleBody): Promise<PresetBundle> {
	const result = await exportBundle({ body });
	if (result.error || !result.data) throw exportFailure(result);
	return result.data;
}

/** Export items or collections with their pictures and files, as a zip. */
export async function exportArchive(
	body: ExportBundleBody,
	{ keepLocation, signal }: { keepLocation: boolean; signal?: AbortSignal }
): Promise<Blob> {
	const result = await exportBundleArchive({
		body: { ...body, remove_location: !keepLocation },
		parseAs: 'blob',
		signal
	});
	if (result.error || !(result.data instanceof Blob)) throw exportFailure(result);
	return result.data;
}

function exportFailure(result: { error?: unknown; response?: Response | null }): Error {
	const { title, description } = networkAwareError(result);
	return new Error(description ?? title);
}

// Whether a schema has a location field, a table column included, that shows less than exactly.
function hasReducedPlace(schema: unknown): boolean {
	const properties = (schema as { properties?: Record<string, object> } | null)?.properties;
	return Object.values(properties ?? {}).some((prop) => {
		const meta = readPropMeta(prop);
		return meta.kind === 'location'
			? precisionOf(meta.precision) !== 'exact'
			: hasReducedPlace((prop as { items?: unknown }).items);
	});
}

/** Whether the server rounded places in this file, as a field of its items asks. */
export function roundsPlaces(bundle: PresetBundle): boolean {
	return [
		...(bundle.item_types ?? []).map((t) => t.attributes_schema),
		...(bundle.relationship_types ?? []).map((t) => t.attributes_schema),
		...(bundle.items ?? []).map((i) => i.extra_schema)
	].some(hasReducedPlace);
}

/** Parse a bundle file's text, checking only the envelope. The server validates the rest. */
export function parseBundleText(text: string): PresetBundle {
	let data: unknown;
	try {
		data = JSON.parse(text);
	} catch {
		throw new Error("This file isn't valid JSON");
	}
	if (
		typeof data !== 'object' ||
		data === null ||
		(data as { format?: unknown }).format !== BUNDLE_FORMAT ||
		!Array.isArray((data as { presets?: unknown }).presets)
	) {
		throw new Error("This isn't a file Menagerist exported");
	}
	return data as PresetBundle;
}

/** The date as `2026-12-23`, in the browser's own zone, for a filename. */
function localDay(now: Date): string {
	const month = String(now.getMonth() + 1).padStart(2, '0');
	const day = String(now.getDate()).padStart(2, '0');
	return `${now.getFullYear()}-${month}-${day}`;
}

/** Trigger a browser download of a bundle as a JSON file. */
export function downloadBundle(
	bundle: PresetBundle,
	filename = presetFilename('menagerist-saved-fields')
): void {
	saveBlob(new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' }), filename);
}

/** Trigger a browser download of `blob`. */
export function saveBlob(blob: Blob, filename: string): void {
	const url = URL.createObjectURL(blob);
	const anchor = document.createElement('a');
	anchor.href = url;
	anchor.download = filename;
	anchor.click();
	URL.revokeObjectURL(url);
}

/** The kind a section holds. Its import and export only handle presets of this kind. */
export type PackSectionKind = PresetResponse['kind'];

/** A message when a bundle holds presets of other kinds, or null when every one fits the section. */
export function bundleKindMismatch(bundle: PresetBundle, kind: PackSectionKind): string | null {
	const others = bundle.presets.filter((preset) => preset.kind !== kind).length;
	if (others === 0) return null;
	const noun = kindNoun(kind, others);
	return others === 1
		? `1 item in this file is not a ${noun}`
		: `${others} items in this file are not ${noun}`;
}

/** A readable name for a kind; `count` picks the plural. */
export function kindNoun(kind: PackSectionKind, count: number): string {
	const names: Record<PackSectionKind, [singular: string, plural: string]> = {
		field: ['field', 'fields'],
		field_set: ['field group', 'field groups'],
		choice_list: ['list', 'lists'],
		unit_list: ['unit list', 'unit lists']
	};
	return count === 1 ? names[kind][0] : names[kind][1];
}

/** A safe file name for one preset's export, e.g. "Condition grades.json". */
export function presetFilename(label: string, now: Date = new Date()): string {
	const safe =
		label
			.replace(/[/:*?"<>|]+/g, ' ')
			.replace(/\s+/g, ' ')
			.trim() || 'preset';
	return `${safe} ${localDay(now)}.json`;
}

/** The same name for a zip, e.g. "Records 2026-12-25.zip". */
export function archiveFilename(label: string, now: Date = new Date()): string {
	return presetFilename(label, now).replace(/\.json$/, '.zip');
}

/**
 * A schema that previews a preset with the normal attributes editor: one field for a
 * field or a list, one per property for a field group. Keys come from the labels.
 */
export function presetExampleSchema(preset: PresetResponse): AttributesSchema {
	const properties: Record<string, JsonSchemaProperty> = {};
	const add = (property: JsonSchemaProperty) => {
		const title = typeof property.title === 'string' ? property.title : preset.label;
		properties[generateFieldKey(title, Object.keys(properties))] = property;
	};
	const definition = preset.definition as Record<string, unknown>;

	if (preset.kind === 'field') {
		add(definition.property as JsonSchemaProperty);
	} else if (preset.kind === 'choice_list') {
		const options = Array.isArray(definition.options) ? definition.options : [];
		add(
			withPropMeta(
				{
					title: preset.label,
					type: 'string',
					enum: options.filter((o): o is string => typeof o === 'string')
				},
				{ kind: 'choice' }
			)
		);
	} else if (preset.kind === 'unit_list') {
		const units = Array.isArray(definition.units) ? (definition.units as UnitEntry[]) : [];
		add(
			withPropMeta(
				{
					title: preset.label,
					type: 'object',
					properties: {
						value: { title: 'Value', type: 'number' },
						unit: { title: 'Unit', type: 'string', enum: units.map((u) => u.key) }
					}
				},
				{ kind: 'quantity', unitList: units }
			)
		);
	} else {
		const group = definition.properties;
		for (const property of Array.isArray(group) ? group : []) add(property as JsonSchemaProperty);
	}

	return { $schema: 'https://json-schema.org/draft/2020-12/schema', type: 'object', properties };
}
