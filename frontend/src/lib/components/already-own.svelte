<script lang="ts">
	import { resolve } from '$app/paths';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';
	import {
		listEdgeTypes,
		type EdgeTypeResponse,
		type NodeResponse,
		type NodeTypeResponse
	} from '$lib/api/client';
	import DuplicateItemDialog from '$lib/components/duplicate-item-dialog.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { asApplied } from '$lib/edge-types';
	import { findNamesake } from '$lib/namesake';

	// A warning, never a block: owning two of something is normal. It looks only within the chosen
	// type, as a book and a film with one title are not the same thing.
	let {
		name,
		type,
		typeLabel,
		types,
		onopen
	}: {
		name: string;
		/** The chosen item type's slug; nothing is checked without one. */
		type: string | null;
		typeLabel: string;
		/** With the person's item types, "Add another copy" is offered, through the Duplicate dialog. */
		types?: NodeTypeResponse[];
		/** The link was followed, so a dialog around this can close. */
		onopen?: () => void;
	} = $props();

	let found = $state<NodeResponse | null>(null);
	let copying = $state(false);
	let edgeTypes = $state<EdgeTypeResponse[]>([]);

	async function startCopy() {
		// The dialog offers to connect the copy to the original, which needs the connection types.
		const result = await listEdgeTypes({ query: { limit: 100 } });
		edgeTypes = asApplied(result.data ?? []);
		copying = true;
	}

	async function copied(copy: NodeResponse) {
		toast.success('Copy added', { description: copy.name });
		onopen?.();
		await goto(resolve('/items/[id]', { id: copy.id }));
	}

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
			{#if types}
				<Button
					variant="link"
					size="sm"
					class="h-auto p-0 font-medium underline underline-offset-4 pointer-coarse:min-h-11"
					onclick={startCopy}
				>
					Add another copy
				</Button>
			{/if}
		</p>
	{/if}
</div>

{#if found && types}
	<DuplicateItemDialog
		open={copying}
		node={found}
		{types}
		{edgeTypes}
		onOpenChange={(v) => (copying = v)}
		onDuplicated={copied}
	/>
{/if}
