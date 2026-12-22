<script lang="ts">
	import { resolve } from '$app/paths';
	import type { NodeResponse } from '$lib/api/client';
	import { findNamesake } from '$lib/namesake';

	// A warning, never a block: owning two of something is normal. It looks only within the chosen
	// type, as a book and a film with one title are not the same thing.
	let {
		name,
		type,
		typeLabel,
		onopen
	}: {
		name: string;
		/** The chosen item type's slug; nothing is checked without one. */
		type: string | null;
		typeLabel: string;
		/** The link was followed, so a dialog around this can close. */
		onopen?: () => void;
	} = $props();

	let found = $state<NodeResponse | null>(null);

	$effect(() => {
		const wanted = name.trim();
		const slug = type;
		found = null;
		if (!slug || !wanted) return;
		let current = true;
		const timer = setTimeout(async () => {
			const namesake = await findNamesake(slug, wanted);
			if (current) found = namesake;
		}, 300);
		return () => {
			current = false;
			clearTimeout(timer);
		};
	});
</script>

<div aria-live="polite" class="text-sm empty:hidden">
	{#if found}
		<p class="break-words">
			You may already own this: a {typeLabel} called “{found.name}”.
			<a
				href={resolve('/items/[id]', { id: found.id })}
				class="font-medium underline underline-offset-4 pointer-coarse:inline-block pointer-coarse:py-2"
				onclick={() => onopen?.()}
			>
				Open it
			</a>
		</p>
	{/if}
</div>
