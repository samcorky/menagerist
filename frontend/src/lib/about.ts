import type {
	EnrichmentProviderResponse,
	SourceCreditResponse,
	VersionDetailResponse
} from '$lib/api/client';
import { formatDateTime } from '$lib/format-date';

// The credit each outside source asks to be shown while it is used. A source that is off is
// still credited while a picture kept from it exists (`SourceCreditResponse.turned_off`).

export type Credit = {
	key: string;
	label: string;
	notice: string;
	logo: string | null;
	/** Where the source lives, for its name to link to. */
	website: string | null;
	/** The source is off and is credited only for the pictures already kept from it. */
	turnedOff: boolean;
};

// A source's logo, shown beside its credit: a file in `credit-logos` named for the source's key
// (`tmdb.svg`, or a PNG where the source has no SVG), so adding a source's logo is adding a
// file. TMDB's terms ask for its logo beside its notice, less prominent than our own branding.
const LOGO_FILES = import.meta.glob<string>('./credit-logos/*.{svg,png}', {
	eager: true,
	query: '?url',
	import: 'default'
});
const LOGOS = new Map(
	Object.entries(LOGO_FILES).map(([path, url]) => [
		path.replace(/^.*\/(.+)\.(svg|png)$/, '$1'),
		url
	])
);

/** The credits the server says are owed: the sources that are on and any kept from while off. */
export function creditsFromList(credits: readonly SourceCreditResponse[]): Credit[] {
	return credits.map((c) => ({
		key: c.key,
		label: c.label,
		notice: c.attribution,
		logo: LOGOS.get(c.key) ?? null,
		website: c.website,
		turnedOff: c.turned_off
	}));
}

export function creditsFor(providers: EnrichmentProviderResponse[]): Credit[] {
	return providers.flatMap((p) =>
		p.attribution
			? [
					{
						key: p.key,
						label: p.label,
						notice: p.attribution,
						logo: LOGOS.get(p.key) ?? null,
						website: p.website ?? null,
						turnedOff: false
					}
				]
			: []
	);
}

/** The product's name as people read it: the package name (`menagerist`) with capitals. */
export function productName(packageName: string): string {
	return packageName
		.split(/[-_\s]+/)
		.filter(Boolean)
		.map((word) => word.charAt(0).toUpperCase() + word.slice(1))
		.join(' ');
}

export type BuildRow = { label: string; value: string };

/** The facts worth quoting in a bug report about this build, in display order. */
export function buildRows(info: VersionDetailResponse): BuildRow[] {
	const rows: BuildRow[] = [];
	if (info.branch != null) rows.push({ label: 'Branch', value: info.branch });
	if (info.short_sha != null) {
		const dirty = info.dirty === true ? ' (dirty)' : '';
		rows.push({ label: 'Commit', value: `${info.short_sha}${dirty}` });
	}
	if (info.build_timestamp != null) {
		rows.push({ label: 'Built', value: formatDateTime(info.build_timestamp).local });
	}
	rows.push({ label: 'Migration', value: info.migration_head.join(', ') || 'none' });
	return rows;
}
