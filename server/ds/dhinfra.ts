const DHINFRA_API_KEY: string = process.env.DHINFRA_AUTHORIZATION_KEY ?? "";

export async function dhinfraChatCompletion(request: any): Promise<any> {
	return fetch("https://api.dhinfra.uni-graz.at/v1/chat/completions", {
		method: "POST",
		headers: {
			Authorization: `Bearer ${DHINFRA_API_KEY}`,
			Accept: "application/json",
			"Content-Type": "application/json",
		},
		body: JSON.stringify(request),
	});
}
