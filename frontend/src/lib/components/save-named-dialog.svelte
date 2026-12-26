<script lang="ts">
	import { tick, type Snippet } from 'svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';

	// Asks for a name and saves something under it: a smart collection or a view.
	let {
		open = $bindable(false),
		title,
		intro,
		action,
		maxlength,
		validate,
		save,
		children
	}: {
		open?: boolean;
		title: string;
		intro: string;
		/** The words on the button that saves. */
		action: string;
		/** Leave out where characters are counted otherwise than a field does. */
		maxlength?: number;
		/** What is wrong with a name, or null. */
		validate: (name: string) => string | null;
		/** Save it; resolves with why it could not be, or null once it is, which closes this. */
		save: (name: string) => Promise<string | null>;
		/** Anything else to choose, under the name. */
		children?: Snippet;
	} = $props();

	let name = $state('');
	let touched = $state(false);
	let saving = $state(false);
	let saveError = $state<string | null>(null);
	let wasOpen = false;
	let nameEl = $state<HTMLInputElement | null>(null);

	const nameHint = $derived(validate(name));
	const showNameHint = $derived(touched && nameHint !== null);
	const nameId = $props.id();

	// Start from a blank form each time the dialog opens.
	$effect(() => {
		if (open && !wasOpen) {
			name = '';
			touched = false;
			saveError = null;
		}
		wasOpen = open;
	});

	function handleOpenChange(next: boolean) {
		if (!next && saving) return;
		open = next;
	}

	async function handleSubmit(event: SubmitEvent) {
		event.preventDefault();
		touched = true;
		if (nameHint !== null || saving) return;
		saving = true;
		saveError = null;
		try {
			saveError = await save(name);
			if (saveError === null) open = false;
		} finally {
			saving = false;
		}
		if (saveError !== null) {
			await tick();
			nameEl?.focus();
		}
	}
</script>

<!-- Stays open while it saves, or why it could not would not be seen. -->
<ResponsiveDialog.Root bind:open={() => open, handleOpenChange}>
	<ResponsiveDialog.Content {title} size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={handleSubmit} novalidate>
			<ResponsiveDialog.Body class="space-y-4 px-1">
				<p class="text-sm text-muted-foreground">
					{intro}
				</p>
				<div class="space-y-1.5">
					<Label for="{nameId}-name">Name</Label>
					<Input
						id="{nameId}-name"
						bind:ref={nameEl}
						bind:value={name}
						{maxlength}
						required
						autocomplete="off"
						aria-invalid={showNameHint}
						aria-describedby={showNameHint ? `${nameId}-hint` : undefined}
						onblur={() => (touched = true)}
					/>
					{#if showNameHint}
						<p id="{nameId}-hint" class="text-sm text-destructive">{nameHint}</p>
					{/if}
				</div>
				{@render children?.()}
				{#if saveError}
					<p role="alert" class="text-sm text-destructive">{saveError}</p>
				{/if}
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button type="button" variant="outline" onclick={() => handleOpenChange(false)}>
					Cancel
				</Button>
				<Button type="submit" disabled={saving}>
					{saving ? 'Saving…' : action}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
