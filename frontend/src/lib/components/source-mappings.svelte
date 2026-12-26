<script lang="ts">
	import { ArrowRight, X } from '@lucide/svelte';
	import IconButton from '$lib/components/icon-button.svelte';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import { sourceFieldName } from '$lib/review';
	import type { MappingTarget } from '$lib/saved-mappings';

	// The choices remembered for one of a type's sources: where each of its fields goes, to
	// change or forget.
	let {
		sourceName,
		mapping,
		targets,
		onchange,
		onforget
	}: {
		sourceName: string;
		mapping: Record<string, string>;
		targets: readonly MappingTarget[];
		onchange: (sourceField: string, target: string) => void;
		onforget: (sourceField: string) => void;
	} = $props();

	const id = $props.id();
	const entries = $derived(Object.entries(mapping));
	const known = $derived(new Set(targets.map((target) => target.key)));
</script>

<details class="basis-full">
	<summary class="cursor-pointer py-1 text-xs text-muted-foreground pointer-coarse:min-h-11">
		Saved mappings ({entries.length})
	</summary>
	<ul aria-label="Saved mappings for {sourceName}" class="space-y-2 pt-1">
		{#each entries as [sourceField, target] (sourceField)}
			{const name = $derived(sourceFieldName(sourceField))}
			<li class="flex flex-wrap items-center gap-x-2 gap-y-1">
				<span class="min-w-24 basis-full break-words sm:grow sm:basis-0">{name}</span>
				<ArrowRight
					class="size-3.5 shrink-0 text-muted-foreground max-sm:hidden"
					aria-hidden="true"
				/>
				<NativeSelect.Root
					id="{id}-{sourceField}"
					class="min-w-0 flex-1 sm:w-44 sm:flex-none"
					aria-label="Where {name} goes"
					value={target}
					onchange={(e) => onchange(sourceField, e.currentTarget.value)}
				>
					{#if !known.has(target)}
						<NativeSelect.Option value={target}>{target}</NativeSelect.Option>
					{/if}
					{#each targets as choice (choice.key)}
						<NativeSelect.Option value={choice.key}>{choice.label}</NativeSelect.Option>
					{/each}
				</NativeSelect.Root>
				<IconButton
					labelOnTouch={false}
					label="Forget where {name} goes"
					onclick={() => onforget(sourceField)}
				>
					<X />
				</IconButton>
				{#if !known.has(target)}
					<span class="basis-full text-xs text-destructive">No longer a field of this type</span>
				{/if}
			</li>
		{/each}
	</ul>
	<p class="pt-1 text-xs text-muted-foreground">
		A forgotten field is matched by name again when you next review.
	</p>
</details>
