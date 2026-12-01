import type { EnrichmentProviderResponse, VersionDetailResponse } from '$lib/api/client';
import { formatDateTime } from '$lib/format-date';

// The credit each outside source asks to be shown while it is used. The server lists only the
// sources an administrator has turned on, so a source that is off is never credited.

export type Credit = {
	key: string;
	label: string;
	notice: string;
	logo: string | null;
	/** Where the source lives, for its name to link to. */
	website: string | null;
};

// A source's approved logo, where its terms ask for one: a file in `credit-logos` named for the
// source's key (`tmdb.svg`), so adding a source's logo is adding a file. TMDB's terms ask for its
// logo beside its notice, less prominent than our own branding.
const LOGO_FILES = import.meta.glob<string>('./credit-logos/*.svg', {
	eager: true,
	query: '?url',
	import: 'default'
});
const LOGOS = new Map(
	Object.entries(LOGO_FILES).map(([path, url]) => [path.replace(/^.*\/(.+)\.svg$/, '$1'), url])
);

export function creditsFor(providers: EnrichmentProviderResponse[]): Credit[] {
	return providers.flatMap((p) =>
		p.attribution
			? [
					{
						key: p.key,
						label: p.label,
						notice: p.attribution,
						logo: LOGOS.get(p.key) ?? null,
						website: p.website ?? null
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
