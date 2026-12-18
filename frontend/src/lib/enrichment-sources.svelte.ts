import { listEnrichmentProviders, type EnrichmentProviderResponse } from '$lib/api/client';

/**
 * The enrichment sources this server has turned on, read once a session and shared: the sidebar
 * shows Sources only while there is one, and the Sources page and search popup ask them. A failed
 * read leaves the list as it was, so a passing network fault never hides the page, and a read that
 * finds the same list leaves it alone, so what depends on it does not start again.
 */
class EnrichmentSources {
	providers = $state<EnrichmentProviderResponse[]>([]);
	#loading: Promise<void> | null = null;

	/** Whether at least one source is turned on. */
	get on(): boolean {
		return this.providers.length > 0;
	}

	/** Read the sources, once; `refresh` reads them again, after a setting changed. */
	load(refresh = false): Promise<void> {
		if (this.#loading && !refresh) return this.#loading;
		this.#loading = listEnrichmentProviders()
			.then((result) => {
				if (result.data && JSON.stringify(result.data) !== JSON.stringify(this.providers)) {
					this.providers = result.data;
				}
			})
			.catch(() => {});
		return this.#loading;
	}

	/** Replace the list, for a caller that already read it (and for tests). */
	set(providers: EnrichmentProviderResponse[]) {
		this.providers = providers;
	}
}

export const enrichmentSources = new EnrichmentSources();

/** Whether saving a setting can turn a source on or off: each source's own settings group. */
export const changesSources = (key: string) => key.startsWith('enrichment_');
