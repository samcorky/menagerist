import { describe, expect, it } from 'vitest';
import type { SettingResponse } from '$lib/api/client';
import { panelOpen, sourcePanel } from '$lib/source-settings';

const setting = (key: string, value: unknown) => ({ key, value }) as unknown as SettingResponse;

describe('sourcePanel', () => {
	const items = [
		setting('enrichment_tmdb.cache_ttl', '24 h'),
		setting('enrichment_tmdb.enabled', true),
		setting('enrichment_tmdb.lookups_per_second', 4)
	];

	it('takes the switch into the header and leaves the rest in the panel, in order', () => {
		const panel = sourcePanel('enrichment_tmdb', items);

		expect(panel?.enabled.key).toBe('enrichment_tmdb.enabled');
		expect(panel?.rest.map((item) => item.key)).toEqual([
			'enrichment_tmdb.cache_ttl',
			'enrichment_tmdb.lookups_per_second'
		]);
		expect(panel?.on).toBe(true);
	});

	it('is off when the switch is off or has no value', () => {
		expect(sourcePanel('enrichment_tmdb', [setting('enrichment_tmdb.enabled', false)])?.on).toBe(
			false
		);
		expect(sourcePanel('enrichment_tmdb', [setting('enrichment_tmdb.enabled', null)])?.on).toBe(
			false
		);
	});

	it('is nothing for a group that is not a source, or has no switch', () => {
		expect(sourcePanel('backup', [setting('backup.enabled', true)])).toBeNull();
		expect(
			sourcePanel('enrichment_tmdb', [setting('enrichment_tmdb.cache_ttl', '1 h')])
		).toBeNull();
	});
});

describe('panelOpen', () => {
	it('is open for a source that is on and shut for one that is off, until chosen', () => {
		expect(panelOpen(undefined, true, false)).toBe(true);
		expect(panelOpen(undefined, false, false)).toBe(false);
	});

	it('follows what the person chose by hand', () => {
		expect(panelOpen(false, true, false)).toBe(false);
		expect(panelOpen(true, false, false)).toBe(true);
	});

	it('is open to land a link on a setting inside it, whatever was chosen', () => {
		expect(panelOpen(false, false, true)).toBe(true);
	});
});
