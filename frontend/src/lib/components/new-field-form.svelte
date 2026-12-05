<script lang="ts">
	import { untrack } from 'svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import '$lib/field-types';
	import { getDescriptor } from '$lib/field-types/registry';
	import type { NewFieldKind } from '$lib/new-field';

	// The name and kind of a field to add to this item, started from what the source calls it.
	let {
		name,
		kinds,
		onadd,
		oncancel
	}: {
		/** The source's name for the value, as a label. */
		name: string;
		/** The kinds that could hold the value, the suggested one first. */
		kinds: NewFieldKind[];
		/** Add the field; resolves to why it could not be, or null. */
		onadd: (label: string, kind: NewFieldKind) => Promise<string | null>;
		oncancel: () => void;
	} = $props();

	const id = $props.id();
	let label = $state(untrack(() => name));
	let kind = $state<NewFieldKind>(untrack(() => kinds[0]));
	let adding = $state(false);
	let problem = $state<string | null>(null);

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		adding = true;
		problem = await onadd(label, kind);
		adding = false;
		if (problem === null) oncancel();
	}
</script>

<form class="w-full space-y-2 rounded-lg border bg-muted/40 p-3" onsubmit={submit}>
	<div class="grid gap-2 sm:grid-cols-[1fr_12rem]">
		<div class="min-w-0 space-y-1">
			<label class="text-xs text-muted-foreground" for="{id}-name">Field name</label>
			<Input id="{id}-name" bind:value={label} maxlength={100} required />
		</div>
		<div class="min-w-0 space-y-1">
			<label class="text-xs text-muted-foreground" for="{id}-kind">Field type</label>
			<NativeSelect.Root id="{id}-kind" class="w-full" bind:value={kind}>
				{#each kinds as option (option)}
					<NativeSelect.Option value={option}>
						{getDescriptor(option)?.label ?? option}
					</NativeSelect.Option>
				{/each}
			</NativeSelect.Root>
		</div>
	</div>
	{#if problem}
		<p class="text-sm text-destructive" role="alert">{problem}</p>
	{/if}
	<div class="flex flex-wrap items-center justify-between gap-2">
		<p class="text-xs text-muted-foreground">Only this item gets the field.</p>
		<div class="flex gap-2">
			<Button type="button" variant="ghost" size="sm" onclick={oncancel}>Not now</Button>
			<Button type="submit" size="sm" disabled={adding || label.trim() === ''}>Add field</Button>
		</div>
	</div>
</form>
