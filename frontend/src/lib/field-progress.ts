import { readPropMeta } from '$lib/prop-meta';
import type { JsonSchemaProperty } from '$lib/schema-types';

/** A figure shown against a total: "14 of 20", with a bar. */
export type FieldProgress = {
	done: number;
	total: number;
	/** Whole-number completion from 0 to 100; full once past the total. */
	percent: number;
};

/** The key of the number field a field is shown as progress against, if it names one. */
export function progressAgainst(prop: JsonSchemaProperty): string | null {
	const against = readPropMeta(prop).against;
	return typeof against === 'string' && against !== '' ? against : null;
}

function figure(raw: unknown): number | null {
	if (typeof raw === 'number') return Number.isFinite(raw) ? raw : null;
	if (typeof raw !== 'string' || raw.trim() === '') return null;
	const parsed = Number(raw);
	return Number.isFinite(parsed) ? parsed : null;
}

/**
 * What a field reads as against its total, or null to show it as a plain number: there is no
 * total chosen, either figure is missing, or the total is not above zero (so there is nothing
 * to be a share of). `valueOf` reads a field of the same item, stored or worked out.
 */
export function fieldProgress(
	prop: JsonSchemaProperty,
	value: unknown,
	valueOf: (key: string) => unknown
): FieldProgress | null {
	const against = progressAgainst(prop);
	if (against === null) return null;
	const done = figure(value);
	const total = figure(valueOf(against));
	if (done === null || total === null || total <= 0) return null;
	return { done, total, percent: Math.round(Math.min(Math.max(done / total, 0), 1) * 100) };
}
