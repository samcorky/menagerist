import { listEnrichmentProviders, type EnrichmentProviderResponse } from '$lib/api/client';

let providers: Promise<EnrichmentProviderResponse[]> | null = null;

/**
 * The outside sources an administrator has turned on, read once and kept for the session, so a
 * badge can name a source ("TMDB") and a picture can be checked for being saveable. A read that
 * fails is an empty list, so a badge falls back to the source's key.
 */
export function enrichmentProviders(): Promise<EnrichmentProviderResponse[]> {
	providers ??= listEnrichmentProviders()
		.then((result) => result.data ?? [])
		.catch(() => []);
	return providers;
}
