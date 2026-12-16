<script lang="ts">
	import { Link2 } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { createEdge, getNode } from '$lib/api/client';
	import { errorMessage, networkAwareError } from '$lib/api/errors';
	import { parentsByType } from '$lib/connection-limits';
	import { asApplied, fetchAllEdgeTypes } from '$lib/edge-types';
	import { fetchAllNodeTypes } from '$lib/node-types';
	import { waysToConnect, type Way } from '$lib/record-connect';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';

	// Two of the person's items that a source says are linked, with no connection between them:
	// this makes one (#368). It is asked for, never made on its own, and which connection it is
	// comes from the connection types and their limits, not from what the records are.
	let {
		ownId,
		otherId,
		ownTitle,
		title,
		onconnected
	}: {
		/** The item the page's record is. */
		ownId: string;
		/** The item the related record is. */
		otherId: string;
		ownTitle: string;
		/** The related record's name. */
		title: string;
		onconnected: (otherId: string) => void;
	} = $props();

	const id = $props.id();
	let open = $state(false);
	let ways = $state<Way[] | null>(null);
	let slug = $state('');
	let sending = $state(false);
	let error = $state<string | null>(null);

	const chosen = $derived(ways?.find((way) => way.slug === slug) ?? null);

	async function start() {
		open = true;
		ways = null;
		slug = '';
		error = null;
		const [own, other, edgeTypes, itemTypes] = await Promise.all([
			getNode({ path: { node_id: ownId } }),
			getNode({ path: { node_id: otherId } }),
			fetchAllEdgeTypes(),
			fetchAllNodeTypes()
		]);
		if (!own.data || !other.data || !edgeTypes) {
			error = "Couldn't read the connection types. Try again.";
			ways = [];
			return;
		}
		ways = waysToConnect(
			asApplied(edgeTypes),
			{ id: ownId, type: own.data.type ?? null },
			{ id: otherId, type: other.data.type ?? null },
			parentsByType(itemTypes ?? [])
		);
		slug = ways[0]?.slug ?? '';
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (sending || !chosen) return;
		sending = true;
		error = null;
		const result = await createEdge({
			body: { source_id: chosen.sourceId, target_id: chosen.targetId, type: chosen.slug }
		});
		sending = false;
		if (result.error || !result.data) {
			if (!result.response) {
				const { title: heading, description } = networkAwareError(result);
				toast.error(heading, { description });
				return;
			}
			error = errorMessage(result.error);
			return;
		}
		toast.success(`Connected to ${title}`);
		onconnected(otherId);
		open = false;
	}
</script>

<Button
	variant="ghost"
	size="sm"
	class="pointer-coarse:min-h-11"
	aria-label="Connect {ownTitle} to {title}"
	onclick={start}
>
	<Link2 class="size-4" aria-hidden="true" />
	Connect
</Button>

<ResponsiveDialog.Root {open} onOpenChange={(value) => !sending && (open = value)}>
	<ResponsiveDialog.Content title="Connect to {title}" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={submit}>
			<ResponsiveDialog.Body class="space-y-4 px-1">
				{#if ways === null}
					<p class="text-sm text-muted-foreground">Looking at your connection types…</p>
				{:else if ways.length === 0}
					<p class="text-sm text-muted-foreground">
						{error ?? 'None of your connection types joins these two items yet.'}
					</p>
				{:else}
					<div class="space-y-1.5">
						<Label for="{id}-way">{ownTitle}</Label>
						<NativeSelect.Root id="{id}-way" bind:value={slug}>
							{#each ways as way (way.slug)}
								<NativeSelect.Option value={way.slug}>{way.label}</NativeSelect.Option>
							{/each}
						</NativeSelect.Root>
						<p class="text-sm text-muted-foreground" aria-live="polite">{title}</p>
					</div>
					{#if error}
						<p class="text-sm text-destructive" role="alert">{error}</p>
					{/if}
				{/if}
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => (open = false)} disabled={sending}>
					Cancel
				</Button>
				<Button type="submit" disabled={!chosen || sending}>
					{sending ? 'Connecting…' : 'Connect'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
