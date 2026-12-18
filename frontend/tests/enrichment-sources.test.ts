import { afterEach, describe, expect, it, vi } from 'vitest';
import type { EnrichmentProviderResponse } from '$lib/api/client';

const read = vi.fn();
vi.mock('$lib/api/client', () => ({ listEnrichmentProviders: () => read() }));

const { enrichmentSources } = await import('$lib/enrichment-sources.svelte');

const source = (key: string) =>
	({ key, label: key, kinds: [] }) as unknown as EnrichmentProviderResponse;

afterEach(() => {
	enrichmentSources.set([]);
	read.mockReset();
});

describe('enrichmentSources', () => {
	it('reads the list once unless asked to read it again', async () => {
		read.mockResolvedValue({ data: [source('tmdb')] });
		await enrichmentSources.load(true);
		await enrichmentSources.load();
		expect(read).toHaveBeenCalledTimes(1);
		read.mockResolvedValue({ data: [source('tmdb'), source('igdb')] });
		await enrichmentSources.load(true);
		expect(enrichmentSources.providers.map((p) => p.key)).toEqual(['tmdb', 'igdb']);
	});

	it('keeps the same list when a read finds nothing new', async () => {
		read.mockResolvedValue({ data: [source('tmdb')] });
		await enrichmentSources.load(true);
		const before = enrichmentSources.providers;
		read.mockResolvedValue({ data: [source('tmdb')] });
		await enrichmentSources.load(true);
		expect(enrichmentSources.providers).toBe(before);
	});

	it('keeps the list when a read fails', async () => {
		read.mockResolvedValue({ data: [source('tmdb')] });
		await enrichmentSources.load(true);
		read.mockResolvedValue({ error: {} });
		await enrichmentSources.load(true);
		expect(enrichmentSources.providers.map((p) => p.key)).toEqual(['tmdb']);
	});
});
