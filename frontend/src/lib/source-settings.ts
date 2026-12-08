import type { SettingResponse } from '$lib/api/client';
import { providerOfGroup } from '$lib/source-cache';

// How an enrichment source's settings are laid out: a panel headed by its switch, open only when
// the source is on, so a long list of sources reads as a short list of names.

export type SourcePanel = {
	/** The source's "Turned on" setting, which the header carries. */
	enabled: SettingResponse;
	/** Every other setting of the source, kept inside the panel. */
	rest: SettingResponse[];
	/** Whether the source is turned on now. */
	on: boolean;
};

/** The panel for a settings group, or null for a group that is not a source with a switch. */
export function sourcePanel(group: string, items: readonly SettingResponse[]): SourcePanel | null {
	if (providerOfGroup(group) === null) return null;
	const enabled = items.find((item) => item.key === `${group}.enabled`);
	if (!enabled) return null;
	return {
		enabled,
		rest: items.filter((item) => item !== enabled),
		on: enabled.value === true
	};
}

/**
 * Whether a panel shows its settings: what the person chose by hand, else open for a source that
 * is on, and always open for one holding the setting a link points at, so the link has a place
 * to land.
 */
export function panelOpen(
	by_hand: boolean | undefined,
	on: boolean,
	holdsLinked: boolean
): boolean {
	return holdsLinked || (by_hand ?? on);
}
