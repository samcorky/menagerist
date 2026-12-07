import { register } from '../registry';
import { readPropMeta } from '$lib/schema-meta';
import { withPropMeta } from '$lib/prop-meta';
import MediaInput from './MediaInput.svelte';

// A media set: a labelled, ordered place for an item's pictures and files (#1206). It is a field
// so it takes part in everything fields do (order, subtypes, archiving, packs, export), but it
// holds no value; the files are attachments that name it by its key. Shape alone cannot tell it
// from nothing, so it only matches an explicit kind.
register({
	kind: 'media',
	label: 'Media set',
	canBeSubField: false,
	valueless: true,
	searchable: false,
	displayOptions: [
		{
			key: 'display',
			label: 'Takes',
			choices: [
				{ value: 'any', label: 'Any files' },
				{ value: 'images', label: 'Pictures only' },
				{ value: 'video', label: 'Videos only' },
				{ value: 'audio', label: 'Audio only' },
				{ value: 'documents', label: 'Documents only' }
			],
			default: 'any'
		},
		{
			key: 'max',
			label: 'Holds',
			choices: [
				{ value: 'none', label: 'Any number' },
				...[1, 2, 3, 5, 10, 20, 50].map((n) => ({ value: String(n), label: `Up to ${n}` }))
			],
			default: 'none'
		},
		{
			key: 'cover',
			label: 'Cover',
			choices: [
				{ value: 'yes', label: 'Can supply the cover' },
				{ value: 'no', label: 'Never the cover' }
			],
			default: 'yes'
		}
	],
	// `display` (what it takes) is kept in the metadata by the editor; the cover setting and the
	// limit are editor state, so they are written here.
	toSchema: (f) =>
		withPropMeta(
			{ title: f.label, type: 'null' as const },
			{ cover: String(f.config?.cover ?? 'yes'), max: String(f.config?.max ?? 'none') }
		),
	fromSchema: (key, prop, required) =>
		prop.type === 'null' && readPropMeta(prop).kind === 'media'
			? {
					key,
					label: prop.title,
					kind: 'media',
					required,
					options: [],
					subFields: [],
					config: {
						cover: String(readPropMeta(prop).cover ?? 'yes'),
						max: String(readPropMeta(prop).max ?? 'none')
					}
				}
			: null,
	InputWidget: MediaInput
});
