/** A place as the location field holds it while it is edited: every part as text. */
export type ChosenPlace = {
	lat: string;
	lon: string;
	label?: string;
	source?: string;
	accuracy_m?: string;
	/** The place's outline, as JSON. */
	area?: string;
};
