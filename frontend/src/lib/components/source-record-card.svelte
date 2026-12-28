<script lang="ts">
	import { ArrowRight, ExternalLink } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import type { CandidateResponse } from '$lib/api/client';
	import { recordLines } from '$lib/record-lines';

	// One record a source offers, wherever a record is shown: its title and the source's name,
	// then the lines the source gave to tell it apart from the others (a book's author and year,
	// publisher, ISBN), short ones run together on one line, and a picture when it has one. The source's name is a link to the record at
	// the source, when the source gave its address.
	// A record with a page of its own is opened from anywhere on the card: its title link stretches
	// over it, and the action passed in, at the end of the row, sits above as a button of its own.
	// Without one the action can stretch over the card instead (`after:absolute after:inset-0`).
	// Either way the link to the source stays a link of its own.
	let {
		candidate,
		source,
		withPictures = false,
		href,
		editionHref,
		alsoMatched = 0,
		agrees = '',
		action
	}: {
		candidate: CandidateResponse;
		/** Where the record comes from, such as "Open Library". */
		source: string;
		/** Keep room for a picture, so cards without one still line up with those that have one. */
		withPictures?: boolean;
		/** The record's own page in Menagerist, which its title links to, when it has one. */
		href?: string;
		/** Your item holding another edition of this record, when you have one (#1036). */
		editionHref?: string;
		/** How many other items of yours are already matched to this record. */
		alsoMatched?: number;
		/** Which other sources back the record, such as "Wikidata agrees: IMDb nm1". */
		agrees?: string;
		/**
		 * The control at the end of the row. It gets the id of the detail lines, to describe it by,
		 * so a screen reader hears the title and the lines with the button, and whether its button
		 * may stretch over the card, which it may not where the title does.
		 */
		action?: Snippet<[{ describedby: string; stretch: boolean }]>;
	} = $props();

	const id = $props.id();
	// A picture that cannot be loaded leaves the same empty box as no picture.
	let broken = $state(false);
	let loaded = $state(false);
	const lines = $derived(recordLines(candidate.details));
</script>

<div
	data-slot="source-record-card"
	class="relative flex flex-wrap items-start gap-x-3 gap-y-2 px-3 py-3 focus-within:bg-accent hover:bg-accent sm:items-center"
>
	{#if withPictures}
		<!-- The picture keeps its own shape: a square album cover is not cropped to a book's. -->
		<span class="h-[4.5rem] w-16 shrink-0 {loaded ? '' : 'rounded bg-muted'}">
			{#if candidate.image_url && !broken}
				<img
					src={candidate.image_url}
					alt=""
					loading="lazy"
					class="size-full rounded-sm object-contain"
					onload={() => (loaded = true)}
					onerror={() => (broken = true)}
				/>
			{/if}
		</span>
	{/if}
	<span class="flex min-w-0 flex-1 basis-56 flex-col gap-0.5">
		<span class="flex min-w-0 flex-wrap items-baseline gap-x-2">
			{#if href}
				<!-- Stretched over the card, so a click anywhere on it opens the record -->
				<!-- eslint-disable svelte/no-navigation-without-resolve -- the caller resolves it -->
				<a
					{href}
					class="text-sm font-medium break-words underline-offset-4 after:absolute after:inset-0 hover:underline"
				>
					{candidate.title}
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{:else}
				<span class="text-sm font-medium break-words">{candidate.title}</span>
			{/if}
			{#if candidate.url}
				<!-- eslint-disable svelte/no-navigation-without-resolve -- the source's own site, not an app route -->
				<a
					href={candidate.url}
					target="_blank"
					rel="noopener noreferrer"
					class="relative z-10 inline-flex shrink-0 items-center gap-1 text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:text-foreground pointer-coarse:min-h-11"
					aria-label="Open {candidate.title} at {source}, in a new tab"
				>
					{source}
					<ExternalLink class="size-3" aria-hidden="true" />
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{:else}
				<span class="shrink-0 text-xs text-muted-foreground">{source}</span>
			{/if}
		</span>
		<span id="{id}-lines" class="flex flex-col gap-0.5">
			{#each lines as line, index (index)}
				<span
					class="break-words tabular-nums {index === 0
						? 'text-sm text-foreground/80'
						: 'text-xs text-muted-foreground'}"
				>
					{line}
				</span>
			{/each}
		</span>
		{#if agrees}
			<span data-testid="agrees" class="text-xs font-medium">{agrees}</span>
		{/if}
		{#if alsoMatched > 0}
			<span data-testid="also-matched" class="text-xs text-muted-foreground">
				Also matched to {alsoMatched} other {alsoMatched === 1 ? 'item' : 'items'}
			</span>
		{/if}
		{#if editionHref}
			<!-- eslint-disable svelte/no-navigation-without-resolve -- the caller resolves it -->
			<a
				href={editionHref}
				class="relative z-10 inline-flex items-center gap-1 self-start text-xs font-medium underline decoration-muted-foreground/60 underline-offset-4 hover:decoration-foreground pointer-coarse:min-h-11"
			>
				You have another edition
				<ArrowRight class="size-3" aria-hidden="true" />
			</a>
			<!-- eslint-enable svelte/no-navigation-without-resolve -->
		{/if}
	</span>
	{#if href}
		<span class="relative z-10 flex">
			{@render action?.({ describedby: `${id}-lines`, stretch: false })}
		</span>
	{:else}
		{@render action?.({ describedby: `${id}-lines`, stretch: true })}
	{/if}
</div>
