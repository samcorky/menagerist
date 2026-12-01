<script lang="ts">
	import type { CandidateResponse } from '$lib/api/client';

	// One record a source offers as a match: its title, then the lines the source gave to tell it
	// apart from the others (a book's author and year, publisher, ISBN). The whole row is the
	// button, so a screen reader hears the title and the lines together.
	let {
		candidate,
		source,
		action,
		disabled = false,
		onchoose
	}: {
		candidate: CandidateResponse;
		/** Where the record comes from, such as "Open Library". */
		source: string;
		/** The word at the end of the row: "Link" or "Choose", or what is happening. */
		action: string;
		disabled?: boolean;
		onchoose: (candidate: CandidateResponse) => void;
	} = $props();
</script>

<button
	type="button"
	class="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-accent focus-visible:bg-accent disabled:opacity-60 pointer-coarse:min-h-11"
	{disabled}
	onclick={() => onchoose(candidate)}
>
	<span class="flex min-w-0 flex-1 flex-col gap-0.5">
		<span class="flex min-w-0 items-baseline gap-2">
			<span class="truncate text-sm font-medium">{candidate.title}</span>
			<span class="shrink-0 text-xs text-muted-foreground">{source}</span>
		</span>
		{#each candidate.details as line, index (index)}
			<span
				class="break-words tabular-nums {index === 0
					? 'text-sm text-foreground/80'
					: 'text-xs text-muted-foreground'}"
			>
				{line}
			</span>
		{/each}
	</span>
	<span class="shrink-0 rounded-md border px-3 py-1.5 text-sm font-medium">{action}</span>
</button>
