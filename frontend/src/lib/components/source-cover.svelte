<script lang="ts">
	import { untrack } from 'svelte';
	import { listItemSources, lookUpSourceRecord } from '$lib/api/client';
	import CoverPlaceholder from '$lib/components/cover-placeholder.svelte';
	import { enrichmentProviders } from '$lib/provider-labels';
	import { fetchItemsById } from '$lib/fetch-items';
	import { larger, linkedSources, type SourcePicture } from '$lib/source-picture';
	import { sourceLabel } from '$lib/source-pictures';

	// The cover of an item with no picture of its own: the picture of the record it is matched to,
	// shown live and credited to its source (#1082), or the type's icon when there is none, the
	// source is off or it cannot be reached. Adding a photo replaces it.
	let {
		nodeId,
		icon,
		colour,
		initial = null,
		onuploaded
	}: {
		nodeId: string;
		icon?: string | null;
		colour?: string | null;
		/**
		 * The picture the list the person came from already showed for this item. It is drawn at
		 * once, so opening the item does not flash an icon before the picture arrives; the lookups
		 * below give the same picture its credit link.
		 */
		initial?: { provider: string; url: string } | null;
		onuploaded?: () => void;
	} = $props();

	/** Whether the picture at `src` can be loaded, found out before it is shown. */
	function loads(src: string): Promise<boolean> {
		return new Promise((resolve) => {
			const probe = new Image();
			probe.onload = () => resolve(true);
			probe.onerror = () => resolve(false);
			probe.src = src;
		});
	}

	// The card's picture is drawn on the first render, with its source named as its key reads;
	// the lookups below give it the source's own name and a link, and swap in the larger one.
	let picture = $state<SourcePicture | null>(
		untrack(() =>
			initial ? { src: initial.url, credit: sourceLabel([], initial.provider), href: null } : null
		)
	);
	$effect(() => {
		const id = nodeId;
		const known = initial;
		let current = true;
		// Keep what the card showed until the lookups give the real one; otherwise start empty.
		if (!known) picture = null;
		void (async () => {
			// The picture is the one the list shows, never another: it is the list's own pick, asked of
			// the same route when the person did not come from a list, so the two cannot differ. An item
			// the list shows no picture for shows the type's icon here too.
			const pick = known ?? (await fetchItemsById([id]))[0]?.source_picture ?? null;
			if (!current || !pick) return;
			const providers = await enrichmentProviders();
			if (!current) return;
			// The page shows it big, so it asks for the source's larger version of that picture, and
			// changes to it once it has loaded, so nothing is blank on the way and a slow record
			// lookup cannot leave the small one up.
			const credit = sourceLabel(providers, pick.provider);
			const src = larger(pick.url);
			picture = { src: picture?.src ?? src, credit, href: null };
			void loads(src).then((ok) => {
				if (current && ok && picture !== null) picture = { ...picture, src };
			});
			// The record it came from gives the credit its link.
			const sources = await listItemSources({ path: { node_id: id } });
			const source = linkedSources(sources.data ?? []).find(
				(candidate) => candidate.provider === pick.provider
			);
			if (!source?.link) return;
			const record = await lookUpSourceRecord({
				path: {
					provider: source.provider,
					kind: source.link.kind,
					external_id: source.link.external_id
				}
			});
			if (current && picture !== null && record.data) {
				picture = {
					...picture,
					credit: record.data.provider_label,
					href: record.data.record.url ?? null
				};
			}
		})();
		return () => (current = false);
	});
</script>

<CoverPlaceholder {nodeId} {icon} {colour} {picture} {onuploaded} />
