<script lang="ts">
	import type { ChoiceRow } from '$lib/choice-offers';

	// Values no choice of their field matches, each with a box to add it, unticked until asked.
	let {
		rows,
		fields,
		busy = false,
		onchange
	}: {
		rows: ChoiceRow[];
		/** Each field's name, by key. */
		fields: Record<string, string>;
		busy?: boolean;
		onchange: (row: ChoiceRow, add: boolean) => void;
	} = $props();
</script>

{#if rows.length > 0}
	<section aria-label="Not a choice yet" class="space-y-1.5 rounded-xl border px-3 py-2">
		<h3 class="text-sm font-medium">Not a choice yet</h3>
		<ul>
			{#each rows as row (`${row.target}:${row.value}`)}
				<li>
					<label class="flex items-start gap-2 py-1 text-sm pointer-coarse:min-h-11">
						<input
							type="checkbox"
							class="mt-0.5 h-4 w-4 shrink-0 accent-primary"
							checked={row.added}
							disabled={busy}
							onchange={(event) => onchange(row, event.currentTarget.checked)}
						/>
						<span class="min-w-0 break-words">
							Add “{row.value}” to {fields[row.target] ?? row.target}
						</span>
					</label>
				</li>
			{/each}
		</ul>
		<p class="text-xs text-muted-foreground">
			A choice added to an item type's field is offered on every item of the type, and stays if you
			undo.
		</p>
	</section>
{/if}
