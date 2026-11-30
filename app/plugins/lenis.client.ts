import "lenis/dist/lenis.css";

import Lenis from "lenis";

export default defineNuxtPlugin(() => {
	let scrollLockedAt: number | null = null;

	const lenis = new Lenis({
		autoRaf: true,
		duration: 1.2,
		smoothWheel: true,

		virtualScroll: ({ deltaY }) => {
			if (scrollLockedAt !== null && deltaY < 0 && window.scrollY <= scrollLockedAt + 1) {
				return false;
			}

			return true;
		},
	});

	const lockScrollUpAt = (element: HTMLElement) => {
		scrollLockedAt = element.getBoundingClientRect().top + window.scrollY;
	};

	return {
		provide: {
			lenis,
			lockScrollUpAt,
		},
	};
});
