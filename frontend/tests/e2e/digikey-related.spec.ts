import { expect, test } from './fixtures';
import { ownedData, uniqueName } from './helpers';

/**
 * A DigiKey part's page lists the parts DigiKey says go with it, such as the boards built around a
 * sensor chip. The source is answered by the page, so no lookup is spent.
 */
const { makeItem, makeItemType, cleanUp } = ownedData();
test.afterEach(({ request }) => cleanUp(request));

const part = (id: string, title: string, details: string[], items: string[] = []) => ({
	external_id: id,
	title,
	details,
	link_detail: null,
	image_url: null,
	url: `https://www.digikey.co.uk/en/products/detail/${id}`,
	item_ids: items,
	edition_item_ids: []
});

for (const [name, size, file] of [
	['a desktop window', { width: 1000, height: 760 }, 'digikey-related-desktop'],
	['a phone', { width: 390, height: 844 }, 'digikey-related-phone']
] as const) {
	test(`a sensor's page lists the boards used with it on ${name}`, async ({ page, request }) => {
		await page.setViewportSize(size);
		const type = await makeItemType(request, uniqueName('Part'));
		const chip = await makeItem(request, 'BME280', type.slug);
		const board = await makeItem(request, 'Adafruit BME280 breakout', type.slug);
		await page.route(
			'**/api/v1/enrichment/sources/digikey/kinds/part/records/828-1063-1-ND/lookup',
			(route) =>
				route.fulfill({
					json: {
						provider: 'digikey',
						provider_label: 'DigiKey',
						kind: 'part',
						kind_label: 'Parts',
						record: part(
							'828-1063-1-ND',
							'BME280',
							['Bosch Sensortec', 'SENSOR HUMIDITY/PRESSURE/TEMP'],
							[chip.id]
						),
						summary: 'Humidity, Pressure, Temperature Sensor I2C, SPI Output',
						type_ids: [type.id],
						pictures: [],
						groups: [
							{
								key: 'used_with',
								label: 'Used with',
								kind: 'part',
								kind_label: 'Parts',
								type_ids: [type.id],
								records: [
									part(
										'1528-2652-ND',
										'2652',
										['Adafruit Industries LLC', 'SENSOR HUM/PRESS I2C/SPI BME280'],
										[board.id]
									),
									part('1568-13676-ND', '13676', [
										'SparkFun Electronics',
										'BME280 ATMOSPHERIC SENSOR NO HDR'
									]),
									part('1471-1487-ND', 'MIKROE-1978', [
										'MikroElektronika',
										'WEATHER CLICK HUM/PRESS/TEMP'
									])
								]
							}
						]
					}
				})
		);

		await page.goto('/sources/digikey/part/828-1063-1-ND');

		const group = page.getByRole('heading', { name: /Used with/ });
		await expect(group).toBeVisible();
		await expect(page.getByText('SparkFun Electronics')).toBeVisible();
		await expect(page.getByText('MikroElektronika')).toBeVisible();
		const shots = process.env.SHOTS_DIR;
		if (shots) {
			await group.evaluate((el) => el.scrollIntoView({ block: 'start' }));
			await page.screenshot({ path: `${shots}/${file}.png` });
		}
	});
}
