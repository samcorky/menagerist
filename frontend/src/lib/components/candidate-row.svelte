<script lang="ts">
	import type { CandidateResponse } from '$lib/api/client';

	// One record a source offers as a match: its title, then the lines the source gave to tell it
	// apart from the others (a book's author and year, publisher, ISBN). The whole row is the
	// button, so a screen reader hears the title and the lines together. A picture, when the source
	// has one, is shown at the start; it is decoration, as the title says what the record is.
	let {
		candidate,
		source,
		action,
		withPictures = false,
		disabled = false,
		onchoose
	}: {
		candidate: CandidateResponse;
		/** Where the record comes from, such as "Open Library". */
		source: string;
		/** The word at the end of the row: "Link" or "Choose", or what is happening. */
		action: string;
		/** Keep room for a picture, so rows without one still line up with those that have one. */
		withPictures?: boolean;
		disabled?: boolean;
		onchoose: (candidate: CandidateResponse) => void;
	} = $props();

	// A picture that cannot be loaded leaves the same empty box as no picture.
	let broken = $state(false);
</script>

<button
	type="button"
	class="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-accent focus-visible:bg-accent disabled:opacity-60 pointer-coarse:min-h-11"
	{disabled}
	onclick={() => onchoose(candidate)}
>
	{#if withPictures}
		<span class="h-[4.5rem] w-12 shrink-0 overflow-hidden rounded bg-muted">
			{#if candidate.image_url && !broken}
				<img
					src={candidate.image_url}
					alt=""
					loading="lazy"
					class="size-full object-cover"
					onerror={() => (broken = true)}
				/>
			{/if}
		</span>
	{/if}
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
