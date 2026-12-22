<script lang="ts">
	import ProgressBar from '$lib/components/progress-bar.svelte';
	import type { FieldProgress } from '$lib/field-progress';

	// A number shown against a total: the figures in words, and a bar for how far along it is.
	let { progress, label }: { progress: FieldProgress; label: string } = $props();
</script>

<div class="space-y-1.5">
	<p class="tabular-nums">
		<span class="font-medium">{progress.done}</span> of {progress.total}
	</p>
	<ProgressBar
		percent={progress.percent}
		label="{label}: {progress.done} of {progress.total}"
		showPercent={false}
	/>
</div>
