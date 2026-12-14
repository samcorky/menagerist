/** A place as the location field holds it while it is edited: every part as text. */
export type ChosenPlace = {
	lat: string;
	lon: string;
	label?: string;
	source?: string;
	accuracy_m?: string;
	/** The place's outline, as JSON. */
	area?: string;
	/** Address parts the lookup stated, which totals group places by. */
	country?: string;
	region?: string;
	city?: string;
};

const PARTS = ['country', 'region', 'city'] as const;

/** The address parts a looked-up or saved place states, without the empty ones. */
export function addressOf(
	place: Partial<Record<(typeof PARTS)[number], string | null>> | null | undefined
): Pick<ChosenPlace, (typeof PARTS)[number]> {
	return Object.fromEntries(PARTS.flatMap((part) => (place?.[part] ? [[part, place[part]]] : [])));
}
