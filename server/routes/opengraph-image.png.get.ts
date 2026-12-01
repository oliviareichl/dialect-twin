import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { defineEventHandler } from "nuxt/server";
import satori from "satori";
import sharp from "sharp";

const width = 1200;
const height = 630;
const title = "ACDH App";
const description = "ACDH App";

async function createImage() {
	const fontData = await readFile(
		join(process.cwd(), "public", "assets", "fonts", "inter-semibold.ttf"),
	);

	const logo = await readFile(join(process.cwd(), "public", "assets", "images", "logo.svg"));
	const logoSrc = `data:image/svg+xml;base64,${logo.toString("base64")}`;

	const svg = await satori(
		{
			type: "div",
			props: {
				lang: "de",
				style: {
					display: "flex",
					flexDirection: "column",
					gap: 32,
					justifyContent: "center",
					alignItems: "center",
					width: "100%",
					height: "100%",
					padding: 16,
					backgroundColor: "#fff",
				},
				children: [
					{
						type: "img",
						props: {
							src: logoSrc,
							width: 200,
							height: 234,
						},
					},
					{
						type: "div",
						props: {
							style: {
								display: "flex",
								flexDirection: "column",
								alignItems: "center",
								justifyContent: "center",
								gap: 16,
							},
							children: [
								{
									type: "div",
									props: {
										style: {
											fontWeight: 600,
											fontSize: 48,
											textAlign: "center",
											textWrap: "balance",
											/** @see https://github.com/vercel/satori/issues/498 */
											wordBreak: "break-word",
										},
										children: title,
									},
								},
								{
									type: "div",
									props: {
										style: {
											color: "#787f7f",
											fontWeight: 600,
											fontSize: 24,
											textAlign: "center",
											textWrap: "balance",
											/** @see https://github.com/vercel/satori/issues/498 */
											wordBreak: "break-word",
										},
										children: description,
									},
								},
							],
						},
					},
				],
			},
		},
		{
			width,
			height,
			fonts: [{ name: "Inter", data: fontData, weight: 600, style: "normal" }],
		},
	);

	return sharp(Buffer.from(svg)).png().toBuffer();
}

let imagePromise: ReturnType<typeof createImage> | undefined;

export default defineEventHandler(async (event) => {
	const image = await (imagePromise ??= createImage().catch((error: unknown) => {
		imagePromise = undefined;
		throw error;
	}));

	event.res.headers.set("content-type", "image/png");
	event.res.headers.set("cache-control", "public, max-age=31536000, immutable");

	return image;
});
