<script lang="ts">
	import type { ViewResponse } from '$lib/api/client';
	import { slugPatch } from '$lib/collections';
	import SlugField from '$lib/components/slug-field.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Input } from '$lib/components/ui/input/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import { readView, regenerateSlug, renameView, validateViewName } from '$lib/saved-views';

	// Changes a saved view's name and link.
	let {
		open = $bindable(false),
		view,
		onsaved
	}: {
		open?: boolean;
		view: ViewResponse;
		/** Told of every change that was saved, whether or not the dialog has closed. */
		onsaved: (view: ViewResponse) => void;
	} = $props();

	const uid = $props.id();
	let name = $state('');
	let slug = $state('');
	// As it was last read, which a new link made here changes.
	let known = $state.raw<ViewResponse | null>(null);
	let busy = $state<'saving' | 'regenerating' | null>(null);
	let problem = $state<string | null>(null);
	let touched = $state(false);
	let wasOpen = false;

	const nameHint = $derived(touched ? validateViewName(name) : null);

	$effect(() => {
		if (open && !wasOpen) {
			known = view;
			name = view.name;
			slug = view.slug;
			problem = null;
			touched = false;
			// A list does not say when a view changes, so it is read again to be changed.
			void readView(view.id).then((found) => {
				if (found === null) problem = 'This view was deleted.';
			});
		}
		wasOpen = open;
	});

	async function change(
		doing: 'saving' | 'regenerating',
		ask: () => Promise<ViewResponse | string>
	): Promise<ViewResponse | null> {
		busy = doing;
		problem = null;
		const answer = await ask();
		busy = null;
		if (typeof answer === 'string') {
			problem = answer;
			return null;
		}
		known = answer;
		onsaved(answer);
		return answer;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		touched = true;
		if (busy || !known || validateViewName(name)) return;
		const { id } = known;
		const patch = slugPatch(known.slug, slug);
		if (await change('saving', () => renameView(id, { name, ...patch }))) open = false;
	}

	async function regenerate() {
		if (busy || !known) return;
		const { id } = known;
		const changed = await change('regenerating', () => regenerateSlug(id));
		if (changed) slug = changed.slug;
	}
</script>

<ResponsiveDialog.Root {open} onOpenChange={(next) => (busy ? undefined : (open = next))}>
	<ResponsiveDialog.Content title="Edit view" size="md" pinned>
		<form class="flex min-h-0 flex-1 flex-col" onsubmit={save} novalidate>
			<ResponsiveDialog.Body class="space-y-4 px-1">
				<div class="space-y-1.5">
					<Label for="{uid}-name">Name</Label>
					<Input
						id="{uid}-name"
						bind:value={name}
						required
						autocomplete="off"
						aria-invalid={nameHint !== null}
						aria-describedby={nameHint ? `${uid}-hint` : undefined}
						onblur={() => (touched = true)}
					/>
					{#if nameHint}
						<p id="{uid}-hint" class="text-sm text-destructive">{nameHint}</p>
					{/if}
				</div>
				<SlugField
					id="{uid}-slug"
					noun="view"
					bind:value={slug}
					regenerating={busy === 'regenerating'}
					disabled={busy !== null}
					nameUnsaved={known !== null && name.trim() !== known.name}
					onRegenerate={() => void regenerate()}
				/>
				{#if problem}
					<p role="alert" class="text-sm text-destructive">{problem}</p>
				{/if}
			</ResponsiveDialog.Body>
			<ResponsiveDialog.Footer>
				<Button
					type="button"
					variant="outline"
					disabled={busy !== null}
					onclick={() => (open = false)}
				>
					Cancel
				</Button>
				<Button type="submit" disabled={busy !== null}>
					{busy === 'saving' ? 'Saving…' : 'Save'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
