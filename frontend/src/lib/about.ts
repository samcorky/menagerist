import type { EnrichmentProviderResponse } from '$lib/api/client';

// The credit each outside source asks to be shown while it is used. The server lists only the
// sources an administrator has turned on, so a source that is off is never credited.

export type Credit = { key: string; label: string; notice: string; logo: string | null };

// A source's approved logo, where its terms ask for one: files in `static`, by the source's key.
// TMDB's terms ask for its logo beside its notice, less prominent than our own branding.
const LOGOS: Record<string, string> = { tmdb: '/tmdb-logo.svg' };

export function creditsFor(providers: EnrichmentProviderResponse[]): Credit[] {
	return providers.flatMap((p) =>
		p.attribution
			? [{ key: p.key, label: p.label, notice: p.attribution, logo: LOGOS[p.key] ?? null }]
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
