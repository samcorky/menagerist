<script lang="ts">
	import type { CandidateResponse } from '$lib/api/client';
	import SourceRecordCard from '$lib/components/source-record-card.svelte';
	import { Spinner } from '$lib/components/ui/spinner/index.js';

	// The records a source offers for an item, wherever one is chosen to link it to: the item's
	// Sources card, the find dialog and the link dialog. One list, so every screen shows the same
	// record the same way: its card, how many of your other items it is on, its Link button
	// ("Linking…" while it works) and, where the screen offers it, Not a match.
	let {
		records,
		source,
		linking = null,
		ruling = null,
		disabled = false,
		linkWord = 'Link',
		onlink,
		onnotamatch
	}: {
		records: { record: CandidateResponse; otherItems: number }[];
		/** The source's name, such as "TMDB". */
		source: string;
		/** The record being linked, by its id at the source. */
		linking?: string | null;
		/** The record being ruled out, by its id at the source. */
		ruling?: string | null;
		/** Hold every button, while something else is under way. */
		disabled?: boolean;
		/** What the button says: "Link", or "Choose" where it opens the record first. */
		linkWord?: string;
		onlink: (record: CandidateResponse) => void;
		/** Offers Not a match when given. */
		onnotamatch?: (record: CandidateResponse) => void;
	} = $props();

	const withPictures = $derived(records.some(({ record }) => record.image_url !== null));
	const held = $derived(disabled || linking !== null || ruling !== null);
</script>

<ul class="divide-y overflow-hidden rounded-xl border">
	{#each records as { record, otherItems } (record.external_id)}
		<li>
			<SourceRecordCard candidate={record} {withPictures} {source} alsoMatched={otherItems}>
				{#snippet action({ describedby, stretch })}
					<div class="flex shrink-0 gap-2">
						<button
							type="button"
							class={[
								'shrink-0 rounded-md border px-3 py-1.5 text-sm font-medium focus-visible:outline-2 disabled:opacity-60 pointer-coarse:min-h-11',
								// With one button it may answer a press anywhere on the card.
								stretch && !onnotamatch && 'after:absolute after:inset-0'
							]}
							aria-label="{linkWord} {record.title} at {source}"
							aria-describedby={describedby}
							aria-busy={linking === record.external_id}
							data-choice
							disabled={held}
							onclick={() => onlink(record)}
						>
							{#if linking === record.external_id}
								<span class="flex items-center gap-1.5"><Spinner class="size-4" />Linking…</span>
							{:else}
								{linkWord}
							{/if}
						</button>
						{#if onnotamatch}
							<button
								type="button"
								class="shrink-0 rounded-md px-3 py-1.5 text-sm font-medium hover:bg-accent focus-visible:outline-2 disabled:opacity-60 pointer-coarse:min-h-11"
								aria-label="{record.title} at {source} is not a match"
								aria-describedby={describedby}
								aria-busy={ruling === record.external_id}
								disabled={held}
								onclick={() => onnotamatch(record)}
							>
								Not a match
							</button>
						{/if}
					</div>
				{/snippet}
			</SourceRecordCard>
		</li>
	{/each}
</ul>
