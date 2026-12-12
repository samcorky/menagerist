import type { EditorField } from '$lib/schema-types';
import type { DisplayOption } from './registry';

// Options kept in the property's own metadata; the rest are a descriptor's `config`.
const inMeta = (key: string): key is 'display' | 'map' | 'precision' =>
	key === 'display' || key === 'map' || key === 'precision';

/** Current value of a display option for a field (its default when unset). */
export function displayValue(field: EditorField, option: DisplayOption): string {
	const stored = inMeta(option.key) ? field.meta?.[option.key] : field.config?.[option.key];
	return typeof stored === 'string' || typeof stored === 'number' ? String(stored) : option.default;
}

/** Choices for a display option, including a stored value the descriptor does not list. */
export function displayChoices(
	field: EditorField,
	option: DisplayOption
): { value: string; label: string }[] {
	const current = displayValue(field, option);
	return option.choices.some((c) => c.value === current)
		? option.choices
		: [...option.choices, { value: current, label: current }];
}

/** Return the field with a display option changed. The default is stored as "unset". */
export function setDisplayValue(
	field: EditorField,
	option: DisplayOption,
	value: string
): EditorField {
	if (inMeta(option.key)) {
		const meta = { ...field.meta };
		if (value === option.default) delete meta[option.key];
		else meta[option.key] = value;
		return { ...field, meta };
	}
	return { ...field, config: { ...field.config, [option.key]: value } };
}
