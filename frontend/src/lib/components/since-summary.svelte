<script lang="ts">
	import { History, X } from '@lucide/svelte';
	import { resolve } from '$app/paths';
	import { sinceSummary } from '$lib/since.svelte';
</script>

{#if sinceSummary.lines.length > 0}
	<section
		aria-labelledby="since-title"
		class="flex items-start gap-3 rounded-xl border bg-card p-3"
		data-testid="since-summary"
	>
		<History class="mt-0.5 size-4 shrink-0 text-muted-foreground" />
		<div class="min-w-0 flex-1">
			<h2 id="since-title" class="text-sm font-medium">Since you were last here</h2>
			<ul class="mt-1 space-y-0.5 text-sm">
				{#each sinceSummary.lines as line (line.id)}
					<li>
						<a
							href={resolve(line.href as '/items')}
							class="inline-flex min-h-6 items-center text-muted-foreground underline-offset-2 hover:text-foreground hover:underline pointer-coarse:min-h-11"
						>
							{line.text}
						</a>
					</li>
				{/each}
			</ul>
		</div>
		<button
			type="button"
			class="-m-1 flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground pointer-coarse:size-11"
			aria-label="Dismiss"
			onclick={() => sinceSummary.dismiss()}
		>
			<X class="size-4" />
		</button>
	</section>
{/if}
