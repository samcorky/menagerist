import { readPropMeta } from '$lib/prop-meta';
import type { JsonSchemaProperty } from '$lib/schema-types';

/** A figure shown against a total: "14 of 20", with a bar. */
export type FieldProgress = {
	done: number;
	total: number;
	/** Whole-number completion from 0 to 100; full once past the total. */
	percent: number;
};

function figure(raw: unknown): number | null {
	if (typeof raw === 'number') return Number.isFinite(raw) ? raw : null;
	if (typeof raw !== 'string' || raw.trim() === '') return null;
	const parsed = Number(raw);
	return Number.isFinite(parsed) ? parsed : null;
}

/** The keys of the two number fields a progress field reads, or null if it names no field. */
export function progressFields(prop: JsonSchemaProperty): { done: string; total: string } | null {
	const meta = readPropMeta(prop);
	if (meta.kind !== 'progress') return null;
	const { done, total } = meta;
	return typeof done === 'string' && done !== '' && typeof total === 'string' && total !== ''
		? { done, total }
		: null;
}

/**
 * What a progress field reads as, or null to show nothing: it names no fields, either figure is
 * missing, or the total is not above zero (so there is nothing to be a share of). `valueOf`
 * reads a field of the same item, stored or worked out.
 */
export function fieldProgress(
	prop: JsonSchemaProperty,
	valueOf: (key: string) => unknown
): FieldProgress | null {
	const fields = progressFields(prop);
	if (fields === null) return null;
	const done = figure(valueOf(fields.done));
	const total = figure(valueOf(fields.total));
	if (done === null || total === null || total <= 0) return null;
	return { done, total, percent: Math.round(Math.min(Math.max(done / total, 0), 1) * 100) };
}
