<script lang="ts">
	import { Share, Share2 } from '@lucide/svelte';
	import { usesBoxShareMark } from '$lib/share';

	// The app is drawn in the browser only, so the device is known before the first paint.
	let { class: className }: { class?: string } = $props();
	const Icon = usesBoxShareMark() ? Share : Share2;
</script>

<Icon class={className} />
