/**
 * Interface state that outlives a tab switch: held in memory per analysis session, never written to
 * browser storage. A request that finishes after its tab was closed still records its outcome here.
 */
import { useCallback, useState, useSyncExternalStore } from 'react';

const values = new Map<string, unknown>();
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function useSessionState<T>(sid: string, name: string, initial: T) {
  const key = `${sid}:${name}`;
  const [fallback] = useState(() => initial); // one stable object until something is stored
  const read = () => (values.has(key) ? values.get(key) : fallback) as T;
  const value = useSyncExternalStore(subscribe, read);
  const set = useCallback((next: T | ((previous: T) => T)) => {
    const previous = (values.has(key) ? values.get(key) : fallback) as T;
    values.set(key, typeof next === 'function' ? (next as (p: T) => T)(previous) : next);
    listeners.forEach((listener) => listener());
  }, [key, fallback]);
  return [value, set] as const;
}

/** Forget everything about a session that was closed or replaced. */
export function forgetSessionState(sid: string) {
  for (const key of values.keys()) if (key.startsWith(`${sid}:`)) values.delete(key);
}
