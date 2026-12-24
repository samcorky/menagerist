<script lang="ts">
	import type { CollectionExportOptionsResponse } from '$lib/api/client';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { Button } from '$lib/components/ui/button/index.js';

	// A smart collection can go into a file as its conditions or as what it holds now.
	let {
		open,
		options,
		busy = false,
		onChoose,
		onOpenChange
	}: {
		open: boolean;
		options: CollectionExportOptionsResponse | null;
		busy?: boolean;
		onChoose: (as: 'definition' | 'snapshot') => void;
		onOpenChange: (open: boolean) => void;
	} = $props();

	const problem = $derived(options?.definition_problem ?? null);
</script>

<ResponsiveDialog.Root {open} {onOpenChange}>
	<ResponsiveDialog.Content title="Export this collection" size="sm">
		<ResponsiveDialog.Description>
			This collection is made by conditions. Choose what goes in the file.
		</ResponsiveDialog.Description>
		<div class="mt-4 space-y-3">
			<Button
				type="button"
				variant="outline"
				class="h-auto w-full flex-col items-start gap-1 py-3 text-left whitespace-normal pointer-coarse:min-h-11"
				disabled={busy || problem !== null}
				onclick={() => onChoose('definition')}
			>
				<span class="font-medium">Its conditions</span>
				<span class="text-sm font-normal text-muted-foreground">
					{#if problem}
						Not available: {problem}.
					{:else}
						The collection is worked out again wherever the file is imported.
					{/if}
				</span>
			</Button>
			<Button
				type="button"
				variant={problem ? 'default' : 'outline'}
				class="h-auto w-full flex-col items-start gap-1 py-3 text-left whitespace-normal pointer-coarse:min-h-11"
				disabled={busy}
				onclick={() => onChoose('snapshot')}
			>
				<span class="font-medium">What it holds now</span>
				<span
					class={[
						'text-sm font-normal',
						problem ? 'text-primary-foreground/80' : 'text-muted-foreground'
					]}
				>
					The items in it today, as a plain list. The conditions are not kept.
				</span>
			</Button>
		</div>
		<ResponsiveDialog.Footer>
			<Button
				type="button"
				variant="outline"
				class="pointer-coarse:h-11"
				disabled={busy}
				onclick={() => onOpenChange(false)}
			>
				Cancel
			</Button>
		</ResponsiveDialog.Footer>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
