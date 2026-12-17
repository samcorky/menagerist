<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { updateEdge, type EdgeResponse } from '$lib/api/client';
	import { networkAwareError } from '$lib/api/errors';
	import { attributesToRows, rowsToAttributes, type AttributeRow } from '$lib/attribute-rows';
	import AttributesEditor from '$lib/components/attributes-editor.svelte';
	import MediaGallery from '$lib/components/media-gallery.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';
	import type { AttributesSchema } from '$lib/schema-types';
	import { serverErrorsToFields } from '$lib/validation-messages';

	// Edit one connection: its own details, as an item's are edited, and the files kept on it.
	// Open while `edge` is set. A new `edge` (the same connection read again, say after a place
	// was set from its photo) starts the details again from it.
	let {
		edge,
		schema,
		heading,
		returnFocusTo = null,
		onsaved,
		onclose
	}: {
		edge: EdgeResponse | null;
		/** The fields its connection type gives it. */
		schema: AttributesSchema | null;
		/** What the connection is, as the dialog's subtitle: "Written by Matilda". */
		heading: string;
		/** Where focus goes when the dialog closes. */
		returnFocusTo?: HTMLElement | null;
		onsaved: (saved: EdgeResponse) => void;
		onclose: () => void;
	} = $props();

	let rows = $state<AttributeRow[]>([]);
	let errors = $state<Record<string, string> | null>(null);
	let saving = $state(false);

	$effect(() => {
		rows = attributesToRows(edge?.attributes ?? {}, schema);
		errors = null;
	});

	const hasFields = $derived(rows.length > 0 || Object.keys(schema?.properties ?? {}).length > 0);

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (!edge || saving) return;
		saving = true;
		errors = null;
		const result = await updateEdge({
			path: { edge_id: edge.id },
			body: { attributes: rowsToAttributes(rows, schema) }
		});
		if (result.response?.status === 412) {
			toast.error('Edit conflict', {
				description: 'This connection was edited elsewhere - refresh to see the latest version.'
			});
		} else if (result.error || !result.data) {
			const fieldErrors =
				(
					result.error as {
						errors?: Array<{ path?: string; message?: string; keyword?: string; value?: unknown }>;
					} | null
				)?.errors ?? [];
			const placed = serverErrorsToFields(schema, fieldErrors);
			if (Object.keys(placed).length) errors = placed;
			const { title, description } = networkAwareError(result);
			toast.error(title, { description });
		} else {
			toast.success('Saved');
			onsaved(result.data);
		}
		saving = false;
	}
</script>

<ResponsiveDialog.Root
	open={edge !== null}
	onOpenChange={(open) => {
		if (!open) onclose();
	}}
>
	<ResponsiveDialog.Content
		title="Edit connection"
		size="lg"
		pinned
		onCloseAutoFocus={(e) => {
			e.preventDefault();
			returnFocusTo?.focus();
		}}
	>
		{#if edge}
			<ResponsiveDialog.Description class="truncate">{heading}</ResponsiveDialog.Description>
			<ResponsiveDialog.Body class="space-y-6 px-1">
				<!-- A connection type with no fields has no details to edit, only files to keep. -->
				{#if hasFields}
					<form id="edit-connection-form" class="space-y-4" onsubmit={save}>
						<AttributesEditor bind:rows {schema} serverErrors={errors} />
					</form>
				{/if}
				<section class="space-y-3" aria-label="Files on this connection">
					<h3 class="font-heading text-sm font-medium">Files</h3>
					{#key edge.id}
						<MediaGallery targetId={edge.id} targetType="edge" />
					{/key}
				</section>
			</ResponsiveDialog.Body>
			{#if hasFields}
				<ResponsiveDialog.Footer>
					<Button type="button" variant="outline" onclick={onclose}>Cancel</Button>
					<Button type="submit" form="edit-connection-form" disabled={saving}>
						{saving ? 'Saving…' : 'Save'}
					</Button>
				</ResponsiveDialog.Footer>
			{/if}
		{/if}
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
