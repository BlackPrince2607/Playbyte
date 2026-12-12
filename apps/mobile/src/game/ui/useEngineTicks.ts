import { useEffect } from "react";

/**
 * Drive `engine.tick` on animation frames once `tickMs` has elapsed.
 * requestAnimationFrame tracks the display clock more closely than setInterval,
 * which is what arcade motion needs on Android.
 */
export function useEngineTicks(active: boolean, tickMs: number, tick: () => void) {
  useEffect(() => {
    if (!active || !tickMs) return;
    let raf = 0;
    let last = 0;
    const loop = (t: number) => {
      if (!last || t - last >= tickMs) {
        last = t;
        tick();
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [active, tickMs, tick]);
}
