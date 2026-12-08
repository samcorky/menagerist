// What an administrator sees when clearing the lookups an outside source has cached.

const PREFIX = 'enrichment_';

/** The source a settings group belongs to (`enrichment_tmdb` is `tmdb`), or null for any other. */
export function providerOfGroup(group: string): string | null {
	if (!group.startsWith(PREFIX) || group.length === PREFIX.length) return null;
	return group.slice(PREFIX.length);
}

const COUNT = new Intl.NumberFormat('en-GB');

/** The line shown after clearing: how many went, and from which source (null: every source). */
export function clearedMessage(entries: number, sources: number, label: string | null): string {
	const from = label ?? (sources === 1 ? 'the source' : 'every source');
	if (entries === 0) return label ? `${label} had nothing cached` : 'No source had anything cached';
	return `Cleared ${COUNT.format(entries)} cached ${entries === 1 ? 'lookup' : 'lookups'} from ${from}`;
}
