import type { Position } from './parse';

/**
 * The device's position, asked for only when called, or why it cannot be had. Nothing is
 * remembered.
 */
export function currentPosition(): Promise<Position | string> {
	if (!window.isSecureContext || !navigator.geolocation) {
		return Promise.resolve('Your position is only available over a secure (https) connection.');
	}
	return new Promise((resolve) => {
		navigator.geolocation.getCurrentPosition(
			({ coords }) =>
				resolve({ lat: coords.latitude, lon: coords.longitude, accuracy: coords.accuracy }),
			(error) =>
				resolve(
					error.code === error.PERMISSION_DENIED
						? 'Location access was refused. You can allow it for this site in your browser.'
						: 'Your position could not be found. Try again, or type it.'
				),
			{ enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
		);
	});
}
