import type { SettingResponse } from '$lib/api/client';
import { normaliseQuantity, unitList } from '$lib/field-types/units/units';
import type { JsonSchemaProperty } from '$lib/json-schema';
import { readPropMeta } from '$lib/prop-meta';

/** A value a setting can hold: one scalar, or a list of strings. */
export type SettingValue = boolean | number | string | string[];

/** The settings of one group, which a section may share with others. */
export type SettingPart = { group: string; label: string; items: SettingResponse[] };

/**
 * What one section of a settings page shows: a group on its own, or several groups the server
 * gathers under one heading (`section_title`). `group` is the section's key, a group's key or the
 * heading's slug.
 */
export type SettingGroup = {
	group: string;
	label: string;
	items: SettingResponse[];
	parts: SettingPart[];
};

/** The prefix of each setting's element id, which a link's `#` fragment points at. */
const SETTING_ID_PREFIX = 'setting-';

/** The element id of a setting's heading. */
export function settingId(key: string): string {
	return `${SETTING_ID_PREFIX}${key}`;
}

/** The setting a URL fragment (`#setting-<key>`) points at, or null for any other fragment. */
export function settingKeyFromHash(hash: string): string | null {
	const id = hash.startsWith('#') ? hash.slice(1) : hash;
	if (!id.startsWith(SETTING_ID_PREFIX) || id.length === SETTING_ID_PREFIX.length) return null;
	try {
		return decodeURIComponent(id.slice(SETTING_ID_PREFIX.length));
	} catch {
		return null;
	}
}

/** A heading as a key for the address: "Enrichment sources" is `enrichment-sources`. */
const slug = (text: string) =>
	text
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, '-')
		.replace(/^-|-$/g, '');

/**
 * Settings grouped for display, in the order each section first appears. Groups the server puts
 * in one section (`section_title`) share an entry, each kept as a part of it.
 */
export function groupSettings(items: SettingResponse[]): SettingGroup[] {
	const sections = new Map<string, SettingGroup>();
	for (const item of items) {
		const key = item.section_title ? slug(item.section_title) : item.group;
		let entry = sections.get(key);
		if (!entry) {
			// The server names each group (`group_title`) and section, so every page and search agree.
			entry = {
				group: key,
				label: item.section_title || item.group_title || item.group,
				items: [],
				parts: []
			};
			sections.set(key, entry);
		}
		let part = entry.parts.find((p) => p.group === item.group);
		if (!part) {
			part = { group: item.group, label: item.group_title || item.group, items: [] };
			entry.parts.push(part);
		}
		part.items.push(item);
		entry.items.push(item);
	}
	return [...sections.values()];
}

/**
 * The form's view of a setting's schema property. The API says `integer` where the form
 * widgets know `number`, so an integer becomes a number that must be a whole one.
 */
export function formProp(schemaProperty: unknown): JsonSchemaProperty {
	const prop = { ...(schemaProperty as Record<string, unknown>) };
	if (prop.type === 'integer') {
		prop.type = 'number';
		prop.multipleOf = 1;
	}
	return prop as unknown as JsonSchemaProperty;
}

/** The options of a fixed-choice setting (a string with an `enum`), or null for any other. */
export function choicesOf(prop: JsonSchemaProperty): string[] | null {
	return prop.type === 'string' && 'enum' in prop ? prop.enum : null;
}

/** The properties of the settings schema document, by setting key. */
export function schemaProperties(schema: unknown): Record<string, unknown> {
	if (typeof schema === 'object' && schema !== null && 'properties' in schema) {
		const props = (schema as { properties: unknown }).properties;
		if (typeof props === 'object' && props !== null) return props as Record<string, unknown>;
	}
	return {};
}

/** Where a value came from, in the words the page uses. */
export function sourceLabel(item: Pick<SettingResponse, 'source'>): string {
	switch (item.source) {
		case 'env':
			return 'Set by your deployment';
		case 'env_default':
			return "This server's default";
		case 'instance':
		case 'user':
			return 'Changed here';
		default:
			return 'Default';
	}
}

/** Why a setting cannot be changed here, or null when it can. */
export function lockedNote(item: Pick<SettingResponse, 'locked' | 'env_name'>): string | null {
	if (!item.locked) return null;
	const where = item.env_name ? ` (${item.env_name})` : '';
	return `Your deployment sets this${where}. Remove it there to change it here.`;
}

/** A reminder that a change needs a restart, or null. */
export function restartNote(item: Pick<SettingResponse, 'restart_required'>): string | null {
	return item.restart_required ? 'A change takes effect after a restart.' : null;
}

/** A saved value that no longer passes the setting's rules is ignored; say so. */
export function staleNote(item: Pick<SettingResponse, 'stored_invalid'>): string | null {
	return item.stored_invalid
		? 'The saved value is no longer valid, so the default is in use. Save a new value to replace it.'
		: null;
}

export type Coerced = { ok: true; value: SettingValue } | { ok: false; message: string };

/**
 * Turn what a widget holds into the value to save, or say what is wrong with it.
 * Number inputs hand over text; a schedule is trimmed, and an empty one means off.
 */
export function coerce(prop: JsonSchemaProperty, raw: unknown): Coerced {
	if (prop.type === 'number') {
		if (typeof raw === 'number' && Number.isFinite(raw)) return check(prop, raw);
		const text = typeof raw === 'string' ? raw.trim() : '';
		if (text === '') return { ok: false, message: 'Enter a number.' };
		const value = Number(text);
		if (!Number.isFinite(value)) return { ok: false, message: 'Enter a number.' };
		return check(prop, value);
	}
	if (prop.type === 'string') {
		const choices = choicesOf(prop);
		if (choices !== null) {
			return typeof raw === 'string' && choices.includes(raw)
				? { ok: true, value: raw }
				: { ok: false, message: 'Choose one of the options.' };
		}
		if (readPropMeta(prop).kind === 'units') return coerceUnits(prop, raw);
		return typeof raw === 'string'
			? { ok: true, value: raw.trim() }
			: { ok: false, message: 'Enter some text.' };
	}
	if (prop.type === 'boolean') {
		// The boolean field's toggle writes 'true' and 'false', as item values are stored.
		if (typeof raw === 'boolean') return { ok: true, value: raw };
		if (raw === 'true') return { ok: true, value: true };
		if (raw === 'false') return { ok: true, value: false };
		return { ok: false, message: 'Choose yes or no.' };
	}
	if (Array.isArray(raw) && raw.every((item) => typeof item === 'string')) {
		return { ok: true, value: raw as string[] };
	}
	return { ok: false, message: 'This value is not valid.' };
}

/** A number and a unit from the setting's list, kept as the normalised text (`2 GiB`). */
function coerceUnits(prop: JsonSchemaProperty, raw: unknown): Coerced {
	const units = unitList(readPropMeta(prop).units);
	const text = typeof raw === 'string' ? normaliseQuantity(raw, units ?? []) : null;
	return text === null
		? { ok: false, message: 'Enter an amount and choose a unit.' }
		: { ok: true, value: text };
}

function check(prop: JsonSchemaProperty & { type: 'number' }, value: number): Coerced {
	if (prop.multipleOf === 1 && !Number.isInteger(value)) {
		return { ok: false, message: 'Use a whole number.' };
	}
	if (prop.minimum !== undefined && value < prop.minimum) {
		return { ok: false, message: `Must be at least ${prop.minimum}.` };
	}
	if (prop.maximum !== undefined && value > prop.maximum) {
		return { ok: false, message: `Must be at most ${prop.maximum}.` };
	}
	return { ok: true, value };
}

/** Whether a draft differs from the setting's current value once coerced. */
export function isChanged(
	prop: JsonSchemaProperty,
	current: SettingValue,
	draft: unknown
): boolean {
	const coerced = coerce(prop, draft);
	if (!coerced.ok) return true;
	return JSON.stringify(coerced.value) !== JSON.stringify(current);
}

/** The body of an update that changes one setting. */
export function updateBody(
	key: string,
	value: SettingValue
): { values: Record<string, SettingValue> } {
	return { values: { [key]: value } };
}

/** The group a setting belongs to, or null when no setting has that key. */
export function groupOfSetting(items: SettingResponse[], key: string | null): string | null {
	return items.find((item) => item.key === key)?.group ?? null;
}

/**
 * The section to show: the one asked for, else the one holding the setting a link points at, else
 * the first. Either may name a section or one group of it. An unknown name falls back rather than
 * showing nothing; an empty list gives ''.
 */
export function pickSection(
	groups: SettingGroup[],
	requested: string | null,
	settingGroup: string | null = null
): string {
	for (const candidate of [requested, settingGroup]) {
		const found = groups.find(
			(g) => g.group === candidate || g.parts.some((part) => part.group === candidate)
		);
		if (candidate !== null && found) return found.group;
	}
	return groups[0]?.group ?? '';
}
