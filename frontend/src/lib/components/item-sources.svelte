<script lang="ts">
	import { Link as LinkIcon, Unlink } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import {
		listItemSources,
		unlinkItemFromRecord,
		type ItemSourceLinkResponse,
		type ItemSourceResponse
	} from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import IconButton from '$lib/components/icon-button.svelte';
	import LinkRecordDialog from '$lib/components/link-record-dialog.svelte';
	import * as Card from '$lib/components/ui/card/index.js';
	import { linkedTo, withLink, withoutLink, wordsFor } from '$lib/item-sources';

	// The outside sources the item's type is enriched from, and whether the item is matched to a
	// record at each. It draws nothing until it knows there is a source to offer, so an item whose
	// type has none looks exactly as it did.
	let {
		nodeId,
		nodeName,
		typeSlug
	}: {
		nodeId: string;
		nodeName: string;
		/** Changes when the item's type does, to read the sources again. */
		typeSlug: string | null;
	} = $props();

	let sources = $state<ItemSourceResponse[]>([]);
	// The dialog keeps its source after it closes, so it is never asked to draw one that is gone.
	let dialogSource = $state<ItemSourceResponse | null>(null);
	let dialogOpen = $state(false);
	let unlinking = $state<string | null>(null);

	// Only the latest read may land, so changing the type quickly cannot show an old type's sources.
	let requestId = 0;

	$effect(() => {
		void typeSlug;
		void load(nodeId);
	});

	async function load(id: string) {
		const mine = ++requestId;
		const result = await listItemSources({ path: { node_id: id } });
		if (mine !== requestId) return;
		// A failure only hides the card: the item page works without it.
		sources = result.data ?? [];
	}

	function handleLinked(provider: string, link: ItemSourceLinkResponse) {
		sources = withLink(sources, provider, link);
	}

	async function unlink(source: ItemSourceResponse) {
		unlinking = source.provider;
		const result = await unlinkItemFromRecord({
			path: { node_id: nodeId, provider: source.provider }
		});
		unlinking = null;
		if (result.error) {
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
			return;
		}
		sources = withoutLink(sources, source.provider);
		toast.success(`Unlinked from ${source.provider_label}`);
	}
</script>

{#if sources.length > 0}
	<Card.Root data-testid="item-sources">
		<Card.Header>
			<Card.Title class="font-heading">Sources</Card.Title>
		</Card.Header>
		<Card.Content>
			<ul class="divide-y">
				{#each sources as source (source.provider)}
					{@const words = wordsFor(source)}
					<li class="flex items-center gap-3 py-2 first:pt-0 last:pb-0">
						<div class="min-w-0 flex-1">
							<p class="truncate text-sm font-medium">{source.provider_label}</p>
							<p class="text-xs text-muted-foreground">{words.status}</p>
						</div>
						{#if linkedTo(source)}
							<IconButton
								labelOnTouch={false}
								label={words.action}
								disabled={unlinking === source.provider}
								onclick={() => void unlink(source)}
							>
								<Unlink />
							</IconButton>
						{:else}
							<IconButton
								labelOnTouch={false}
								label={words.action}
								onclick={() => {
									dialogSource = source;
									dialogOpen = true;
								}}
							>
								<LinkIcon />
							</IconButton>
						{/if}
					</li>
				{/each}
			</ul>
		</Card.Content>
	</Card.Root>
{/if}

{#if dialogSource}
	<LinkRecordDialog
		open={dialogOpen}
		itemId={nodeId}
		itemName={nodeName}
		source={dialogSource}
		onOpenChange={(open) => (dialogOpen = open)}
		onLinked={handleLinked}
	/>
{/if}
