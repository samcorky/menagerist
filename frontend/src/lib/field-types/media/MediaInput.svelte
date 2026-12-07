<script lang="ts">
	import type { JsonSchemaProperty } from '$lib/json-schema';

	// A media set holds files, not a value, so the item form has nothing to edit here: the
	// item page draws the set's gallery at this field's place instead.
	let { prop }: { prop: JsonSchemaProperty } = $props();
</script>

<p class="text-sm text-muted-foreground">Files are added under {prop.title} on the item page.</p>
