import data from '$shared/data/units.json' with { type: 'json' };

// The reading rules match backend/src/app/shared_kernel/units.py; both run the cases in
// shared/contracts/units.json.

export type Unit = { key: string; label: string; factor?: number };

/** The shipped list of units called `name` (see shared/data/units.json), or undefined. */
export function unitList(name: string | undefined): Unit[] | undefined {
	const lists = data.lists as Record<string, { units: Unit[] }>;
	return name === undefined ? undefined : lists[name]?.units;
}

/** Every shipped list, for a quantity field to start its own units from. */
export function allUnitLists(): { name: string; label: string; units: Unit[] }[] {
	const lists = data.lists as Record<string, { label: string; units: Unit[] }>;
	return Object.entries(lists).map(([name, list]) => ({
		name,
		label: list.label,
		units: list.units
	}));
}

const PARTS = /^\s*(\d+(?:\.\d+)?)\s*([A-Za-z]+)\s*$/;

/** A typed quantity as its number text and unit, or null when it is not a number then a unit. */
export function parseQuantity(text: string, units: Unit[]): { number: string; unit: Unit } | null {
	const match = PARTS.exec(text);
	if (!match) return null;
	const unit = units.find((u) => u.key.toLowerCase() === match[2].toLowerCase());
	return unit ? { number: match[1], unit } : null;
}

/** The kept form of a typed quantity (`2gib` is `2 GiB`, `1.50 GiB` is `1.5 GiB`), or null. */
export function normaliseQuantity(text: string, units: Unit[]): string | null {
	const parsed = parseQuantity(text, units);
	if (!parsed) return null;
	// Kept as text: Number() would turn a tiny or huge value into exponent form.
	const [whole, fraction = ''] = parsed.number.split('.');
	const digits = fraction.replace(/0+$/, '');
	const number = `${whole.replace(/^0+(?=\d)/, '')}${digits ? `.${digits}` : ''}`;
	return `${number} ${parsed.unit.label}`;
}

/** The quantity in the list's first unit, rounded down to a whole one, or null. */
export function toBase(text: string, units: Unit[]): number | null {
	const parsed = parseQuantity(text, units);
	return parsed && parsed.unit.factor !== undefined
		? Math.floor(Number(parsed.number) * parsed.unit.factor)
		: null;
}
