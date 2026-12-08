import type { ItemSourceResponse, SourceRecordResponse } from '$lib/api/client';

// A source's picture shown live on a matched item that has none of its own (#1082). It is never
// stored as the item's media: it is loaded through the server's picture route each time and credited
// to its source, so it is not taken for the person's own photo.

export type SourcePicture = {
	src: string;
	credit: string;
	href: string | null;
	/** The larger version, shown over `src` once it has loaded, so nothing is blank between them. */
	full?: string;
};

/**
 * The address of the larger version of a picture the server serves from a source. The item page
 * shows the picture at about twice what a card does, so the small one would be soft. It is the
 * same picture, still shown live and not kept.
 */
export function larger(src: string): string {
	if (src.includes('size=')) return src;
	return `${src}${src.includes('?') ? '&' : '?'}size=large`;
}

/** The sources an item is matched to, in the order the item's type lists them. */
export function linkedSources(sources: readonly ItemSourceResponse[]): ItemSourceResponse[] {
	return sources.filter((source) => source.link !== null);
}

/** The picture of a record, or of the same thing at another source, with who to credit. */
export function pictureOf(view: SourceRecordResponse): SourcePicture | null {
	if (view.record.image_url) {
		return {
			src: view.record.image_url,
			credit: view.provider_label,
			href: view.record.url ?? null
		};
	}
	const other = view.pictures[0];
	return other
		? { src: other.image_url, credit: other.provider_label, href: other.url ?? null }
		: null;
}
