import { describe, it, expect } from 'vitest';
import contract from '$shared/contracts/settings-widgets.json';
import { coreForProp } from '../src/lib/field-types';
import { coerce, formProp } from '../src/lib/settings-form';

// The same file is read by backend/tests/modules/settings/adapters/platform/test_settings_widgets_contract.py:
// the server must only produce the schema shapes listed here, and the settings page must have a
// widget for each one, and save what that widget hands over.

type Shape = (typeof contract.shapes)[number];

/** The schema property the server would send for a shape. */
function propertyFor(shape: Shape): Record<string, unknown> {
	const property: Record<string, unknown> = { type: shape.match.type };
	if (shape.match.kind) {
		property['x-menagerist'] = {
			kind: shape.match.kind,
			...('units' in shape ? { units: shape.units } : {})
		};
	}
	if ('enum' in shape) property.enum = shape.enum;
	if (shape.match.type === 'array') property.items = { type: 'string' };
	return property;
}

describe('settings widgets contract', () => {
	it.each(contract.shapes)('picks the $widget widget for $name', (shape) => {
		const core = coreForProp(formProp(propertyFor(shape)));

		expect(core?.kind ?? null).toBe(shape.widget);
	});

	it.each(contract.shapes.filter((s) => s.widget !== null))(
		'saves what the $widget widget hands over for $name',
		(shape) => {
			const prop = formProp(propertyFor(shape));

			for (const raw of shape.accepts) {
				expect(coerce(prop, raw).ok, `accepts ${JSON.stringify(raw)}`).toBe(true);
			}
			for (const raw of shape.rejects) {
				expect(coerce(prop, raw).ok, `rejects ${JSON.stringify(raw)}`).toBe(false);
			}
		}
	);
});
