import { placesBody, type PlaceChoices } from '$lib/place-choices';
import type {
	ApplyComparisonRequest,
	CombinedReviewResponse,
	CombinedRowResponse,
	NewChoiceRequest,
	NewFieldRequest,
	OfferedPictureResponse,
	SourceStateResponse
} from '$lib/api/client';

// The review of all of an item's sources side by side: each item field with what every source
// offers, a tick, and where they differ, whose value to take. The server compares them; this is
// only what the person has ticked and picked, and the words for it.

export type CombinedChoices = {
	/** Whether each item field is ticked, by field. */
	ticks: Record<string, boolean>;
	/** The source whose value each field takes; null for a combined list, taken as proposed. */
	picks: Record<string, string | null>;
};

const offeredBy = (row: CombinedRowResponse, provider: string | null | undefined) =>
	row.offers.some((offer) => offer.provider === provider);

/**
 * What is ticked and picked for a review the server has just sent. A field the person touched
 * keeps their tick, and their pick while that source still offers it.
 */
export function choicesFor(
	review: CombinedReviewResponse,
	touched: ReadonlySet<string>,
	before: CombinedChoices
): CombinedChoices {
	const ticks: Record<string, boolean> = {};
	const picks: Record<string, string | null> = {};
	for (const row of review.rows) {
		const field = row.target;
		const kept = touched.has(field);
		ticks[field] = kept ? before.ticks[field] === true : row.ticked;
		const fallback = row.combined ? null : (row.chosen_from[0] ?? row.offers[0].provider);
		const picked = before.picks[field];
		const stands = offeredBy(row, picked) || (row.combined && picked === null);
		picks[field] = kept && stands ? picked : fallback;
	}
	return { ticks, picks };
}

/** Whether there is a choice to make of whose value a field takes. */
export function canPick(row: CombinedRowResponse): boolean {
	if (!row.combined) return row.outcome === 'differ';
	return row.offers.length > 1 && row.status !== 'same';
}

/** One source's value as a choice: a list by how long it is, being too long to read there. */
export function offerText(value: unknown, text: (value: unknown) => string): string {
	if (!Array.isArray(value)) return text(value);
	return value.length === 1 ? '1 entry' : `${value.length} entries`;
}

/** What would be written for a field, given the source picked. */
export function shownValue(row: CombinedRowResponse, pick: string | null): unknown {
	const offer = row.offers.find((o) => o.provider === pick);
	return offer ? offer.value : row.proposed;
}

export function tickedCount(
	review: CombinedReviewResponse,
	ticks: Record<string, boolean>
): number {
	return review.rows.filter((row) => ticks[row.target]).length;
}

/** Which of the pictures sources offer are ticked, and which of those becomes the cover. */
export type PictureChoices = {
	/** Whether each picture is ticked, by `pictureKey`. */
	ticks: Record<string, boolean>;
	/** The picture to make the cover, or null to leave the item's cover as it is. */
	cover: string | null;
};

export const NO_PICTURES: PictureChoices = { ticks: {}, cover: null };

export const pictureKey = (picture: Pick<OfferedPictureResponse, 'provider' | 'ref'>) =>
	`${picture.provider}:${picture.ref}`;

/** The pictures offered that are ticked, in the order offered. */
export function tickedPictures(
	review: CombinedReviewResponse,
	choices: PictureChoices
): OfferedPictureResponse[] {
	return review.pictures.filter((picture) => choices.ticks[pictureKey(picture)]);
}

/**
 * Tick or untick a picture. The first one ticked becomes the cover when the item has none, and
 * unticking the cover leaves it without one picked.
 */
export function withPictureTick(
	review: CombinedReviewResponse,
	choices: PictureChoices,
	picture: OfferedPictureResponse,
	on: boolean
): PictureChoices {
	const key = pictureKey(picture);
	const ticks = { ...choices.ticks, [key]: on };
	let cover = choices.cover;
	if (!on && cover === key) cover = null;
	if (on && cover === null && !review.has_cover) cover = key;
	return { ticks, cover };
}

/** Make a ticked picture the cover, or with `null`, leave the item's cover as it is. */
export function withCover(choices: PictureChoices, key: string | null): PictureChoices {
	return { ...choices, cover: key };
}

/** What an apply did, in words: the fields filled and the pictures kept. */
export function appliedWords(fields: number, pictures: number): string {
	const filled = fields === 1 ? '1 field' : `${fields} fields`;
	const kept = pictures === 1 ? '1 picture' : `${pictures} pictures`;
	if (fields > 0 && pictures > 0) return `Filled in ${filled} and kept ${kept}`;
	return pictures > 0 ? `Kept ${kept}` : `Filled in ${filled}`;
}

export function applyComparisonBody(
	review: CombinedReviewResponse,
	choices: CombinedChoices,
	records: Record<string, string>,
	mappings: Record<string, Record<string, string>>,
	newFields: NewFieldRequest[] = [],
	newChoices: NewChoiceRequest[] = [],
	pictures: PictureChoices = NO_PICTURES,
	places: Record<string, PlaceChoices> = {}
): ApplyComparisonRequest {
	const fields = review.rows
		.filter((row) => choices.ticks[row.target])
		.map((row) => {
			const provider = choices.picks[row.target];
			return provider ? { target: row.target, provider } : { target: row.target };
		});
	const kept = tickedPictures(review, pictures).map((picture) => ({
		provider: picture.provider,
		ref: picture.ref,
		as_cover: pictures.cover === pictureKey(picture)
	}));
	return {
		version: review.version,
		fields,
		records,
		mappings,
		...(newFields.length > 0 && { new_fields: newFields }),
		...(newChoices.length > 0 && { new_choices: newChoices }),
		...(kept.length > 0 && { pictures: kept }),
		...(Object.values(places).some((chosen) => Object.keys(chosen).length > 0) && {
			places: sourcePlacesBody(places)
		})
	};
}

/** The places chosen at each source, as a read or an apply is sent them. */
export function sourcePlacesBody(places: Record<string, PlaceChoices>) {
	return Object.fromEntries(
		Object.entries(places)
			.filter(([, chosen]) => Object.keys(chosen).length > 0)
			.map(([provider, chosen]) => [provider, placesBody(chosen)])
	);
}

/** The fields with something to decide, and those the item already has as the sources say. */
export function splitRows(rows: CombinedRowResponse[]): {
	open: CombinedRowResponse[];
	settled: CombinedRowResponse[];
} {
	return {
		open: rows.filter((row) => row.status !== 'same'),
		settled: rows.filter((row) => row.status === 'same')
	};
}

/** Tick every field the item has nothing in; the others stay as they were. */
export function tickAllEmpty(
	review: CombinedReviewResponse,
	ticks: Record<string, boolean>
): Record<string, boolean> {
	const next = { ...ticks };
	for (const row of review.rows) {
		if (row.status === 'new') next[row.target] = true;
	}
	return next;
}

const joined = (names: string[]) =>
	names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;

/** How the sources stand on a field, with their names. */
export function outcomeWords(row: CombinedRowResponse, labels: Record<string, string>): string {
	const name = (provider: string) => labels[provider] ?? provider;
	switch (row.outcome) {
		case 'differ':
			return 'Sources differ';
		case 'agree':
			return 'Sources agree';
		case 'merged':
			return row.chosen_from.length
				? `Merged from ${joined(row.chosen_from.map(name))}`
				: 'Nothing to add';
		default:
			return `Only ${name(row.offers[0].provider)}`;
	}
}

/** Why a source takes no part in the review, or null for one that was read. */
export function sourceNote(state: SourceStateResponse): string | null {
	switch (state.status) {
		case 'read':
			return null;
		case 'not_matched':
			return `${state.label}: not linked to a record`;
		case 'off':
			return `${state.label}: turned off`;
		case 'not_kept':
			return `${state.label}: its terms do not let values be kept`;
		default:
			return `${state.label}: ${state.message ?? 'could not be read'}`;
	}
}
