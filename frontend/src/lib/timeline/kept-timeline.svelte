<script lang="ts" module>
	import { SvelteMap } from 'svelte/reactivity';
	import { NO_CHOICES, type TimelineChoices } from './timeline.svelte';

	// How each timeline was left, so that coming back from an item finds it so.
	const left = new SvelteMap<string, TimelineChoices>();
</script>

<script lang="ts">
	import { untrack, type ComponentProps } from 'svelte';
	import Timeline from './timeline.svelte';

	// A timeline that is a way to see a page's list, and so keeps its own choices.
	let {
		memory,
		...rest
	}: Omit<ComponentProps<typeof Timeline>, 'choices' | 'onchoose'> & {
		/** What its choices are remembered under. */
		memory: string;
	} = $props();

	let choices = $state.raw(untrack(() => left.get(memory) ?? NO_CHOICES));
	function choose(changed: TimelineChoices) {
		choices = changed;
		left.set(memory, changed);
	}
</script>

<Timeline {...rest} {choices} onchoose={choose} />
