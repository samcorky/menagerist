<script lang="ts">
	import type { PictureReportResponse } from '$lib/api/client';
	import { filesText, linksText, pictureProblemsText, unusedText } from '$lib/csv-import';
	import { formatSize } from '$lib/format-size';

	// What the pictures zipped with a CSV, or at its web addresses, come to, before anything is added.
	// `again` is when some of the items are there already, perhaps with the same files.
	let { pictures, again = false }: { pictures: PictureReportResponse; again?: boolean } = $props();

	const more = $derived(pictures.problem_count - pictures.problems.length);
</script>

<section class="space-y-2" aria-label="Pictures and files">
	<h3 class="text-sm font-medium">Pictures and files</h3>
	<p class="text-sm">
		{#if pictures.files > 0}
			The rows name {filesText(pictures.files)} from the zip ({formatSize(pictures.files_size)}).
		{:else if !pictures.links}
			No row names a file in the zip.
		{/if}
		{linksText(pictures.links ?? 0)}
		{unusedText(pictures.unused)}
	</p>
	{#if again && (pictures.files > 0 || (pictures.links ?? 0) > 0)}
		<p class="text-xs text-muted-foreground">
			A file an item already has is not added again, and a cover you have is kept.
		</p>
	{/if}
	{#if pictures.problem_count > 0}
		<p class="text-sm">{pictureProblemsText(pictures.problem_count)}</p>
		<ul class="space-y-1 text-sm text-muted-foreground">
			{#each pictures.problems as problem, index (index)}
				<li class="break-words">
					Row {problem.row}, {problem.column}: {problem.name} · {problem.message}
				</li>
			{/each}
			{#if more > 0}
				<li>and {more.toLocaleString('en-GB')} more</li>
			{/if}
		</ul>
	{/if}
</section>
