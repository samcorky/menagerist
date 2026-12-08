<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { clearAllSourceCaches, clearSourceCache } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { Button } from '$lib/components/ui/button/index.js';
	import { clearedMessage } from '$lib/source-cache';

	// Forget the lookups kept for one outside source (or every source): for when a setting was
	// changed or a source corrected a record. Never needed for correctness, since entries expire,
	// and they refill as the source is asked again, so it asks nothing first (design §14).
	let {
		provider = null,
		label = null
	}: {
		/** The source to clear; null clears every source. */
		provider?: string | null;
		/** What the source is called, for the button and the result. */
		label?: string | null;
	} = $props();

	let clearing = $state(false);

	async function clear() {
		if (clearing) return;
		clearing = true;
		const result = provider
			? await clearSourceCache({ path: { provider } })
			: await clearAllSourceCaches();
		clearing = false;
		if (result.error || !result.data) {
			const { title, description } = networkAwareError(result);
			toast.error(title ?? "Couldn't clear the cached lookups", { description });
			return;
		}
		toast.success(clearedMessage(result.data.entries, result.data.sources, label));
	}
</script>

<Button
	type="button"
	variant="outline"
	size="sm"
	class="self-start pointer-coarse:h-11"
	data-testid={provider ? `clear-cache-${provider}` : 'clear-cache-all'}
	disabled={clearing}
	onclick={clear}
>
	{provider
		? `Clear ${label ?? 'this source'}'s cached lookups`
		: "Clear every source's cached lookups"}
</Button>
