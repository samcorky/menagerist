<script lang="ts">
	import { resolve } from '$app/paths';
	import { Pencil, Trash2 } from '@lucide/svelte';
	import type { NodeResponse } from '$lib/api/client';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import type { TypeLook } from '$lib/item-type-look';
	import type { AttributesSchema } from '$lib/schema-types';
	import ItemTypeBadge from './item-type-badge.svelte';
	import NodeCover from './node-cover.svelte';
	import NodeSummary from './node-summary.svelte';
	import TypeIcon from './type-icon.svelte';
	import { CONNECTION_CARD_SIZES, coverSrcset } from '$lib/thumbnail-sizes';

	// One connected item on an item's page: its picture, name and type, with the connection's
	// own details and the buttons that edit or remove it.
	let {
		itemId,
		other,
		look,
		showSourcePicture = true,
		doesNotFit = false,
		repeated = false,
		attributes,
		schema,
		onedit,
		onremove
	}: {
		/** The connected item's id, linked to even before the item itself has loaded. */
		itemId: string;
		other: NodeResponse | undefined;
		look: TypeLook | null;
		/** Whether the type lets a source's picture stand in when the item has no cover. */
		showSourcePicture?: boolean;
		doesNotFit?: boolean;
		/** Another card joins the same two items in the same way. */
		repeated?: boolean;
		/** The connection's own details, and the fields its relationship gives them. */
		attributes: Record<string, unknown>;
		schema: AttributesSchema | null;
		/** Left out when the connection cannot be edited. */
		onedit?: (trigger: HTMLElement) => void;
		onremove: () => void;
	} = $props();

	const name = $derived(other?.name ?? 'View item');
</script>

<article
	class="flex h-full w-36 shrink-0 snap-start flex-col overflow-hidden rounded-xl border bg-card sm:w-full"
	data-testid="connection-card"
>
	<a
		href={resolve('/items/[id]', { id: itemId })}
		class="group flex flex-col focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
	>
		<div class="aspect-square overflow-hidden bg-muted">
			<NodeCover
				nodeId={itemId}
				thumbnailUrl={other?.cover_thumbnail_url ?? null}
				listSrcset={coverSrcset(other)}
				listSizes={CONNECTION_CARD_SIZES}
				sourcePicture={showSourcePicture ? (other?.source_picture ?? null) : null}
				class="size-full"
			>
				<div class="flex size-full items-center justify-center">
					<TypeIcon
						icon={look?.icon}
						colour={look?.colour}
						boxed
						class="size-12 rounded-xl text-2xl"
					/>
				</div>
			</NodeCover>
		</div>
		<p class="px-2.5 pt-2 text-sm leading-tight font-medium break-words group-hover:underline">
			{name}
		</p>
	</a>
	<div class="flex min-w-0 flex-1 flex-col gap-1.5 px-2.5 pt-1.5 pb-1">
		<div class="flex min-w-0 flex-wrap items-center gap-1">
			<ItemTypeBadge {look} />
			{#if doesNotFit}
				<Badge
					variant="outline"
					class="text-muted-foreground"
					title="These items' types no longer match what this connection type allows"
				>
					Doesn't fit
				</Badge>
			{/if}
		</div>
		{#if schema}
			<NodeSummary {attributes} {schema} surface="connection" size="sm" wrap fallback={repeated} />
		{/if}
	</div>
	<div class="mt-auto flex justify-end gap-0.5 px-1 pb-1">
		{#if onedit}
			<Button
				type="button"
				variant="ghost"
				size="icon-sm"
				onclick={(e) => onedit(e.currentTarget)}
				aria-label="Edit connection to {name}"
			>
				<Pencil class="size-4" />
			</Button>
		{/if}
		<Button
			type="button"
			variant="ghost"
			size="icon-sm"
			onclick={onremove}
			aria-label="Remove connection to {name}"
		>
			<Trash2 class="size-4" />
		</Button>
	</div>
</article>
