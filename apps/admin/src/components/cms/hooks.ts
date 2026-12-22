"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(Boolean(path));
  const request = useRef(0);

  const load = useCallback(async () => {
    if (!path) return;
    const id = ++request.current;
    setLoading(true);
    setError(null);
    try {
      const result = (await api(path)) as T;
      if (id === request.current) setData(result);
    } catch (err) {
      if (id === request.current) setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      if (id === request.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    void load();
  }, [load]);

  return { data, error, loading, reload: load, setData };
}
