import type { EnrichmentProviderResponse } from '$lib/api/client';

// The credit each outside source asks to be shown while it is used. The server lists only the
// sources an administrator has turned on, so a source that is off is never credited.

export type Credit = { key: string; label: string; notice: string };

export function creditsFor(providers: EnrichmentProviderResponse[]): Credit[] {
	return providers.flatMap((p) =>
		p.attribution ? [{ key: p.key, label: p.label, notice: p.attribution }] : []
	);
}
