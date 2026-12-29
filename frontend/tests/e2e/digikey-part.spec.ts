import { expect, test } from './fixtures';
import { ownedData, SOURCE_SEARCH, sourcePage, uniqueName } from './helpers';

/**
 * A part linked to DigiKey: its results name the maker, what the part is and where DigiKey files
 * it, under DigiKey's credit. The server is answered by the page, so no lookup is spent.
 */
const { makeItemType, makeItem, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const CREDIT = 'Data from DigiKey.';

// Shaped as DigiKey's search answered for LM317T on 29 December 2026.
const results = [
	{
		external_id: '497-1575-5-ND',
		title: 'LM317T',
		details: [
			'STMicroelectronics',
			'IC REG LINEAR POS ADJ 1.5A TO220',
			'Voltage Regulators - Linear'
		],
		image_url: null,
		url: 'https://www.digikey.co.uk/en/products/detail/stmicroelectronics/LM317T/1123'
	},
	{
		external_id: 'LM317TGOS-ND',
		title: 'LM317TG',
		details: ['onsemi', 'IC REG LIN POS ADJ 1.5A TO220AB', 'Voltage Regulators - Linear'],
		image_url: null,
		url: 'https://www.digikey.co.uk/en/products/detail/onsemi/LM317TG/918484'
	},
	{
		external_id: '296-LM317T/LF01-ND',
		title: 'LM317T/LF01',
		details: [
			'Texas Instruments',
			'IC REG LINEAR POS ADJ 1.5A TO220-3',
			'Voltage Regulators - Linear'
		],
		image_url: null,
		url: 'https://www.digikey.co.uk/en/products/detail/texas-instruments/LM317T-LF01/1234'
	}
];

for (const [name, size, file] of [
	['a desktop window', { width: 1000, height: 700 }, 'digikey-link-desktop'],
	['a phone', { width: 390, height: 760 }, 'digikey-link-phone']
] as const) {
	test(`a part's DigiKey results name the maker and what it is on ${name}`, async ({
		page,
		request
	}) => {
		await page.setViewportSize(size);
		const type = await makeItemType(request, uniqueName('Part'));
		const item = await makeItem(request, 'LM317T', type.slug);
		await page.route('**/enrichment/items/*/sources', (route) =>
			route.fulfill({
				json: [
					{
						provider: 'digikey',
						provider_label: 'DigiKey',
						kind: 'part',
						kind_label: 'Parts',
						link: null,
						attribution: CREDIT,
						website: 'https://www.digikey.com',
						gave: [],
						search_hint: 'Search by part number, or by words describing the part.'
					}
				]
			})
		);
		await page.route(SOURCE_SEARCH, (route) =>
			route.fulfill({ json: sourcePage(results.map((record) => ({ record, others: 0 }))) })
		);

		await page.goto(`/items/${item.id}`);
		await page.getByRole('button', { name: /Link to a record at DigiKey/ }).click();
		const dialog = page.getByRole('dialog');

		await expect(
			dialog.getByRole('button', { name: 'Choose LM317T at DigiKey', exact: true })
		).toBeVisible();
		await expect(dialog.getByText('STMicroelectronics').first()).toBeVisible();
		await expect(dialog.getByText('IC REG LINEAR POS ADJ 1.5A TO220').first()).toBeVisible();
		await expect(dialog.getByText(CREDIT)).toBeVisible();

		const shots = process.env.SHOTS_DIR;
		if (shots) await page.screenshot({ path: `${shots}/${file}.png` });
	});
}
