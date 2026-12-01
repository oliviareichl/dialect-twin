export interface ChatMessage {
	role: "system" | "user" | "assistant";
	content: string;
}

export interface ChatCompletionRequest {
	model: string;
	messages: ChatMessage[];
	temperature?: number;
	resoning_effort: "none" | "minimal" | "low" | "medium" | "high";
	max_tokens?: number;
}

interface ChatCompletionPayload {
	choices?: Array<{
		message?: {
			content?: string;
		};
	}>;
}

export function isDhinfraConfigured(): boolean {
	return Boolean(process.env.DHINFRA_AUTHORIZATION_KEY?.trim());
}

export async function dhinfraChatCompletion(
	request: ChatCompletionRequest,
	timeoutMs = 2500,
): Promise<string | null> {
	const apiKey = process.env.DHINFRA_AUTHORIZATION_KEY?.trim();
	if (!apiKey) return null;

	try {
		const res = await fetch("https://api.dhinfra.uni-graz.at/v1/chat/completions", {
			method: "POST",
			headers: {
				Authorization: `Bearer ${apiKey}`,
				Accept: "application/json",
				"Content-Type": "application/json",
			},
			body: JSON.stringify(request),
			signal: AbortSignal.timeout(timeoutMs),
		});

		if (!res.ok) return null;
		const payload = (await res.json()) as ChatCompletionPayload;
		const content = payload.choices?.[0]?.message?.content?.trim();
		return content && content.length > 0 ? content : null;
	} catch (e) {
		console.error("Error in LLM", e);
		return null;
	}
}
