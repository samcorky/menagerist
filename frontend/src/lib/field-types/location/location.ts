import { register } from '../registry';
import { readPropMeta } from '$lib/prop-meta';
import { blurPlace, locationSummary, precisionOf, type LocationDisplay } from './format';
import LocationInput from './LocationInput.svelte';
import LocationView from './LocationView.svelte';

const displayOf = (stored: unknown): LocationDisplay =>
	stored === 'coordinates' || stored === 'label' ? stored : 'both';

// Matched only by an explicit kind, like money: an object's shape alone says too little.
register({
	kind: 'location',
	label: 'Location',
	canBeSubField: true,
	highlightable: true,
	displayOptions: [
		{
			key: 'display',
			label: 'Show as',
			choices: [
				{ value: 'both', label: 'Place and coordinates' },
				{ value: 'label', label: 'Place' },
				{ value: 'coordinates', label: 'Coordinates' }
			],
			default: 'both'
		},
		{
			key: 'precision',
			label: 'Precision',
			choices: [
				{ value: 'exact', label: 'Exact' },
				{ value: '100m', label: 'About 100 m' },
				{ value: '1km', label: 'About 1 km' },
				{ value: '10km', label: 'About 10 km' }
			],
			default: 'exact'
		},
		{
			key: 'map',
			label: 'Map',
			choices: [
				{ value: 'inline', label: 'Show on the page' },
				{ value: 'button', label: 'Open on request' }
			],
			default: 'inline'
		}
	],
	formatSummary: (value, prop) =>
		locationSummary(
			blurPlace(value, precisionOf(readPropMeta(prop).precision)),
			displayOf(readPropMeta(prop).display)
		) || null,
	formatError: (keyword, value) => {
		// Missing or unreadable parts both mean the position box did not hold a point.
		if (keyword === 'required' || (keyword === 'type' && value === 'number')) {
			return 'Paste a map link, or coordinates such as 51.5074, -0.1278';
		}
		if (keyword !== 'minimum' && keyword !== 'maximum') return null;
		const limit = Math.abs(Number(value));
		if (limit === 90) return 'Latitude must be between -90 and 90';
		return limit === 180 ? 'Longitude must be between -180 and 180' : null;
	},
	toSchema: (f) => ({
		title: f.label,
		type: 'object',
		properties: {
			lat: { title: 'Latitude', type: 'number', minimum: -90, maximum: 90 },
			lon: { title: 'Longitude', type: 'number', minimum: -180, maximum: 180 },
			label: { title: 'Place', type: 'string' },
			source: { title: 'Source', type: 'string', enum: ['typed', 'device', 'lookup', 'photo'] },
			accuracy_m: { title: 'Accuracy in metres', type: 'number', minimum: 0 }
		},
		required: ['lat', 'lon']
	}),
	fromSchema: (key, prop, required) =>
		prop.type === 'object' && readPropMeta(prop).kind === 'location'
			? { key, label: prop.title, kind: 'location', required, options: [], subFields: [] }
			: null,
	InputWidget: LocationInput,
	ViewWidget: LocationView
});
