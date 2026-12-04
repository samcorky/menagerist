import { formatRelativeTime } from '$lib/format-date';

/** What last happened to an item and how long ago: "Added 2 days ago", "Updated just now". */
export function itemActivity(
	item: { created_at: string; updated_at: string; edited_at?: string | null },
	now: Date = new Date()
): string {
	// The person's own last work where it is known, rather than a later change made for them.
	const at = item.edited_at ?? item.updated_at;
	const verb = at === item.created_at ? 'Added' : 'Updated';
	return `${verb} ${formatRelativeTime(at, now)}`;
}
