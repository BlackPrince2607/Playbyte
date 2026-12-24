/** Share one in-flight request when several screens ask for the same history. */
export function createRequestCoalescer<T>(ttlMs: number) {
  let pending: Promise<T> | null = null;
  let cached: T | null = null;
  let cachedAt = 0;
  let started = 0;
  let generation = 0;
  let scope = "";

  return {
    load(fetcher: () => Promise<T>, nextScope = ""): Promise<T> {
      if (nextScope !== scope) {
        generation += 1;
        pending = null;
        cached = null;
        cachedAt = 0;
        started = 0;
        scope = nextScope;
      }
      const now = Date.now();
      if (cached !== null && now - cachedAt < ttlMs) return Promise.resolve(cached);
      if (pending && now - started < ttlMs) return pending;
      const requestGeneration = generation;
      started = now;
      pending = fetcher()
        .then((value) => {
          if (requestGeneration === generation) {
            cached = value;
            cachedAt = Date.now();
            pending = null;
          }
          return value;
        })
        .catch((error) => {
          if (requestGeneration === generation) pending = null;
          throw error;
        });
      return pending;
    },
    reset() {
      generation += 1;
      pending = null;
      cached = null;
      cachedAt = 0;
      started = 0;
    },
  };
}
