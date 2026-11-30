import "lenis/dist/lenis.css";

import Lenis from "lenis";

export default defineNuxtPlugin(() => {
	const lenis = new Lenis({
		autoRaf: true,
		duration: 1.2,
		smoothWheel: true,
	});

	return {
		provide: {
			lenis,
		},
	};
});
