<script lang="ts">
	import { MediaQuery } from 'svelte/reactivity';
	import { Settings2 } from '@lucide/svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Checkbox } from '$lib/components/ui/checkbox/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as NativeSelect from '$lib/components/ui/native-select/index.js';
	import * as Popover from '$lib/components/ui/popover/index.js';
	import { SOLID } from './controls';
	import { DISPLAY, LEAST, MOST, NAMES, type Display } from './display';

	// How the connections map is drawn.
	let { display, onchange }: { display: Display; onchange: (display: Display) => void } = $props();

	const uid = $props.id();
	const reduced = new MediaQuery('(prefers-reduced-motion: reduce)');
	const usual = $derived(JSON.stringify(display) === JSON.stringify(DISPLAY));

	const TICKS = [
		['colour', 'Colour by item type'],
		['icons', 'Icons'],
		['arrows', 'Arrows'],
		['alone', 'Items with no connections here'],
		['bySize', 'Bigger with more connections']
	] as const;
	const NAMES_LABEL: Record<Display['names'], string> = {
		zoomed: 'When zoomed in',
		always: 'Always',
		picked: 'Only around one picked out'
	};
	const SLIDERS = [
		['size', 'Dot size'],
		['spacing', 'Spacing']
	] as const;
</script>

<Popover.Root>
	<Popover.Trigger>
		{#snippet child({ props })}
			<Button {...props} variant="outline" class="{SOLID} pointer-coarse:h-11">
				<Settings2 aria-hidden="true" />
				Display
			</Button>
		{/snippet}
	</Popover.Trigger>
	<Popover.Content
		align="end"
		collisionPadding={8}
		aria-label="Display"
		class="max-h-(--bits-popover-content-available-height) max-w-[calc(100vw-1rem)] gap-3 overflow-y-auto"
	>
		{#each TICKS as [key, label] (key)}
			<div class="flex items-center gap-2 pointer-coarse:min-h-11">
				<Checkbox
					id="{uid}-{key}"
					checked={display[key]}
					onCheckedChange={(on) => onchange({ ...display, [key]: on === true })}
				/>
				<Label for="{uid}-{key}" class="font-normal">{label}</Label>
			</div>
		{/each}
		<div class="flex flex-col gap-1.5">
			<Label for="{uid}-names" class="font-normal">Names</Label>
			<NativeSelect.Root
				id="{uid}-names"
				class="pointer-coarse:h-11"
				value={display.names}
				onchange={(event) => {
					const names = NAMES.find((choice) => choice === event.currentTarget.value);
					if (names) onchange({ ...display, names });
				}}
			>
				{#each NAMES as choice (choice)}
					<NativeSelect.Option value={choice}>{NAMES_LABEL[choice]}</NativeSelect.Option>
				{/each}
			</NativeSelect.Root>
		</div>
		{#each SLIDERS as [key, label] (key)}
			{const set = $derived((event: { currentTarget: HTMLInputElement }) =>
				onchange({ ...display, [key]: Number(event.currentTarget.value) })
			)}
			<div class="flex flex-col gap-1">
				<Label for="{uid}-{key}" class="font-normal">{label}</Label>
				<!-- With reduced motion the map changes once, when the slider is let go. -->
				<input
					id="{uid}-{key}"
					type="range"
					min={LEAST}
					max={MOST}
					step="0.1"
					value={display[key]}
					aria-valuetext={`${Math.round(display[key] * 100)}%`}
					class="h-7 w-full accent-primary pointer-coarse:h-11"
					oninput={reduced.current ? undefined : set}
					onchange={set}
				/>
			</div>
		{/each}
		<Button
			variant="ghost"
			size="sm"
			class="aria-disabled:opacity-50 pointer-coarse:h-11"
			aria-disabled={usual}
			onclick={() => {
				if (!usual) onchange({ ...DISPLAY });
			}}
		>
			Reset
		</Button>
	</Popover.Content>
</Popover.Root>
