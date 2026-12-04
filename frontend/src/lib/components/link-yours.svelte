<script lang="ts">
	import { Link as LinkIcon } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { linkItemToRecord, listItemSources } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';

	// A record known to be one of the person's items by a shared id, where the item is not yet
	// linked at this source (#1103): one button links it. Nothing is drawn unless exactly one item
	// could take the link; with two copies, each is linked from its own page.
	let {
		itemIds,
		provider,
		providerLabel,
		kind,
		externalId,
		title
	}: {
		itemIds: readonly string[];
		provider: string;
		providerLabel: string;
		kind: string;
		externalId: string;
		title: string;
	} = $props();

	// Reading each item's sources is a call apiece; a record is rarely more than a few items.
	const MOST = 3;

	let target = $state<string | null>(null);
	let linking = $state(false);
	let seq = 0;

	$effect(() => {
		void load(itemIds.slice(0, MOST), provider, kind);
	});

	async function load(ids: readonly string[], at: string, of: string) {
		const mine = ++seq;
		target = null;
		const read = await Promise.all(ids.map((id) => listItemSources({ path: { node_id: id } })));
		if (mine !== seq) return;
		const free = ids.filter((_, index) =>
			read[index].data?.some((s) => s.provider === at && s.kind === of && s.link === null)
		);
		target = free.length === 1 ? free[0] : null;
	}

	async function link() {
		if (!target || linking) return;
		linking = true;
		const result = await linkItemToRecord({
			path: { node_id: target, provider },
			body: { external_id: externalId }
		});
		linking = false;
		if (result.error || !result.data) {
			const { title: heading, description } = networkAwareError(result);
			toast.error(heading, { description });
			return;
		}
		target = null;
		toast.success(`Linked to ${title} at ${providerLabel}`);
	}
</script>

{#if target}
	<Button
		variant="ghost"
		size="sm"
		class="pointer-coarse:min-h-11"
		aria-label="Link your item to {title} at {providerLabel}"
		aria-disabled={linking}
		onclick={link}
	>
		<LinkIcon class="size-4" aria-hidden="true" />
		Link
	</Button>
{/if}
