import type { EnrichmentProviderResponse, SourceRecordResponse } from '$lib/api/client';

// The pictures the sources an item is matched to have for it, offered to be kept as the item's
// own (#1205). They are shown live; keeping one saves a copy. Where the source's terms do not let
// its pictures be saved, the person may still keep one, as they could download and upload it, and
// is warned first.

export type SourcePictureOffer = {
	provider: string;
	/** What the source is called, for its badge. */
	label: string;
	/** The source's reference to the picture, which is what saving names. */
	ref: string;
	/** Where to load the small picture to look at. */
	src: string;
	/** The record's page at the source, to credit. */
	recordUrl: string | null;
	/** Whether the source's terms do not let it be saved, so keeping it warns first. */
	restricted: boolean;
	/** Whether the item already holds a copy of it. */
	saved: boolean;
};

/** The source's reference to a picture: the last part of the address the app serves it from. */
export function refOf(imageUrl: string): string | null {
	const found = /\/images\/([^/?#]+)$/.exec(imageUrl);
	if (!found) return null;
	try {
		return decodeURIComponent(found[1]);
	} catch {
		return null;
	}
}

/** A source's name for a badge: as the source calls itself, else its key as words. */
export function sourceLabel(providers: readonly EnrichmentProviderResponse[], key: string): string {
	const known = providers.find((provider) => provider.key === key)?.label;
	if (known) return known;
	const words = key.replace(/[-_]+/g, ' ');
	return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * Every picture the matched records offer: each record's own, then the same thing's pictures at
 * other sources. A picture is listed once however many records name it, and one the item already
 * holds a copy of is marked so it is not saved twice.
 */
export function offersFrom(
	views: readonly SourceRecordResponse[],
	providers: readonly EnrichmentProviderResponse[],
	held: readonly { source_provider?: string | null; source_ref?: string | null }[]
): SourcePictureOffer[] {
	const offers = new Map<string, SourcePictureOffer>();
	const add = (
		provider: string,
		label: string,
		imageUrl: string | null,
		recordUrl: string | null
	) => {
		const ref = imageUrl ? refOf(imageUrl) : null;
		if (!imageUrl || ref === null || offers.has(`${provider}:${ref}`)) return;
		offers.set(`${provider}:${ref}`, {
			provider,
			label,
			ref,
			src: imageUrl,
			recordUrl,
			restricted: !providers.some((p) => p.key === provider && p.pictures_saveable),
			saved: held.some((file) => file.source_provider === provider && file.source_ref === ref)
		});
	};
	for (const view of views) {
		add(view.provider, view.provider_label, view.record.image_url, view.record.url ?? null);
		for (const picture of view.pictures) {
			add(picture.provider, picture.provider_label, picture.image_url, picture.url ?? null);
		}
	}
	return [...offers.values()];
}
