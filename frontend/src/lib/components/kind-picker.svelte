<script lang="ts">
	import ChevronDownIcon from '@lucide/svelte/icons/chevron-down';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import * as Popover from '$lib/components/ui/popover/index.js';
	import type { KindGroup, KindPreset } from '$lib/sources-view';

	// Which kinds of record the Sources page looks in: none ticked is everything. A preset is a
	// shortcut for a set of kinds; ticking applies once the list is closed, so a few ticks ask the
	// sources once, not for every tick.
	let {
		groups,
		presets,
		selected,
		summary,
		onapply
	}: {
		groups: KindGroup[];
		presets: KindPreset[];
		selected: string[];
		summary: string;
		onapply: (keys: string[]) => void;
	} = $props();

	let open = $state(false);
	let draft = $state<string[]>([]);

	function setOpen(next: boolean) {
		if (next) draft = [...selected];
		else if (draft.length !== selected.length || draft.some((key) => !selected.includes(key))) {
			onapply(draft);
		}
		open = next;
	}

	function tick(key: string, on: boolean) {
		draft = on ? [...draft, key] : draft.filter((k) => k !== key);
	}

	function pick(keys: string[]) {
		draft = keys;
		setOpen(false);
	}

	const sameAs = (keys: string[]) =>
		keys.length === draft.length && keys.every((key) => draft.includes(key));
</script>

<Popover.Root {open} onOpenChange={setOpen}>
	<Popover.Trigger>
		{#snippet child({ props })}
			<Button {...props} variant="secondary" size="sm" class="max-w-full rounded-full">
				<span class="truncate">{summary}</span>
				<ChevronDownIcon class="size-4 text-muted-foreground" aria-hidden="true" />
			</Button>
		{/snippet}
	</Popover.Trigger>
	<!-- With every source on the list is longer than the screen, so it scrolls in the room there is. -->
	<Popover.Content
		align="start"
		class="max-h-(--bits-popover-content-available-height) w-80 max-w-[calc(100vw-2rem)] overflow-y-auto"
	>
		<div class="flex flex-wrap gap-1.5">
			<Button
				variant={draft.length === 0 ? 'secondary' : 'outline'}
				size="sm"
				class="rounded-full"
				aria-pressed={draft.length === 0}
				onclick={() => pick([])}
			>
				Everything
			</Button>
			{#each presets as preset (preset.label)}
				<Button
					variant={sameAs(preset.keys) ? 'secondary' : 'outline'}
					size="sm"
					class="rounded-full"
					aria-pressed={sameAs(preset.keys)}
					onclick={() => pick(preset.keys)}
				>
					{preset.label}
				</Button>
			{/each}
		</div>
		{#each groups as group (group.source ?? '')}
			<fieldset class="flex flex-col gap-2">
				{#if group.source}
					<legend class="mb-1 text-xs font-medium text-muted-foreground">{group.source}</legend>
				{/if}
				{#each group.kinds as kind (kind.key)}
					<div class="flex items-center gap-2 pointer-coarse:min-h-11">
						<Checkbox
							id={`kind-${kind.key}`}
							checked={draft.includes(kind.key)}
							onCheckedChange={(on) => tick(kind.key, on === true)}
						/>
						<label for={`kind-${kind.key}`} class="flex-1 text-sm">{kind.label}</label>
					</div>
				{/each}
			</fieldset>
		{/each}
		<Button size="sm" class="self-end" onclick={() => setOpen(false)}>Done</Button>
	</Popover.Content>
</Popover.Root>
