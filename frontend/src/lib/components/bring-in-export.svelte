<script lang="ts">
	import { Upload, X } from '@lucide/svelte';
	import { toast } from 'svelte-sonner';
	import { importUserData } from '$lib/api/client';
	import { uploadErrorMessage } from '$lib/api/errors';
	import FileDrop from '$lib/components/file-drop.svelte';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Label } from '$lib/components/ui/label/index.js';
	import { Spinner } from '$lib/components/ui/spinner/index.js';
	import * as Alert from '$lib/components/ui/alert/index.js';
	import * as ResponsiveDialog from '$lib/components/ui/responsive-dialog/index.js';

	let { open = $bindable(false), onImported }: { open?: boolean; onImported: () => void } =
		$props();

	let file = $state<File | null>(null);
	let busy = $state(false);
	let error = $state<string | null>(null);

	// The import refuses with one of these; each says what to do instead.
	const REFUSALS: Record<string, string> = {
		IncompatibleBackupError:
			"This isn't a personal export, or it was made by a newer version of Menagerist. A backup of a whole server is restored by an administrator from Backups instead.",
		RestoreTargetNotEmptyError:
			'Your account has something in it now, so an export can no longer be brought in.',
		ImportCollisionError:
			'Some of this export is already on this server, so nothing was brought in.'
	};
	function refusal(problem: unknown): string {
		const title = (problem as { title?: string } | undefined)?.title ?? '';
		return REFUSALS[title] ?? 'This export could not be brought in.';
	}

	async function bringIn(event: SubmitEvent) {
		event.preventDefault();
		if (!file || busy) return;
		busy = true;
		error = null;
		try {
			const result = await importUserData({
				body: file,
				headers: { 'Content-Type': 'application/gzip' }
			});
			if (result.response?.status === 409) error = refusal(result.error);
			else if (result.error) error = uploadErrorMessage(result);
			else {
				open = false;
				file = null;
				toast.success('Your export is in');
				onImported();
			}
		} catch {
			error = 'Could not bring in the export. Try again.';
		} finally {
			busy = false;
		}
	}
</script>

<ResponsiveDialog.Root
	{open}
	onOpenChange={(next) => {
		if (!busy) open = next;
	}}
>
	<ResponsiveDialog.Content title="Bring in an export">
		<ResponsiveDialog.Description>
			Brings in everything from an export made on another Menagerist: items, types, collections and
			pictures.
		</ResponsiveDialog.Description>
		<form class="mt-4 space-y-4" onsubmit={bringIn}>
			<div class="space-y-2">
				<Label for="export-archive">Export file</Label>
				<FileDrop
					id="export-archive"
					multiple={false}
					accept=".tar.gz,.gz,application/gzip"
					disabled={busy}
					onFiles={(selected) => (file = selected[0] ?? null)}
				/>
				{#if file}<p class="text-sm text-muted-foreground">{file.name}</p>{/if}
			</div>
			{#if busy}
				<p class="flex items-center gap-2 text-sm text-muted-foreground" role="status">
					<Spinner class="size-4 motion-reduce:animate-none" aria-hidden="true" />Bringing in your
					export. A large one can take a few minutes.
				</p>
			{/if}
			{#if error}<Alert.Root variant="destructive">
					<Alert.Description>{error}</Alert.Description>
				</Alert.Root>{/if}
			<ResponsiveDialog.Footer class="mt-0">
				<Button
					type="button"
					variant="outline"
					class="pointer-coarse:h-11"
					disabled={busy}
					onclick={() => (open = false)}
				>
					<X class="size-4" aria-hidden="true" />Cancel
				</Button>
				<Button type="submit" class="pointer-coarse:h-11" disabled={!file || busy}>
					{#if busy}<Spinner class="motion-reduce:animate-none" aria-hidden="true" />{:else}<Upload
							class="size-4"
							aria-hidden="true"
						/>{/if}{busy ? 'Bringing in…' : 'Bring in export'}
				</Button>
			</ResponsiveDialog.Footer>
		</form>
	</ResponsiveDialog.Content>
</ResponsiveDialog.Root>
