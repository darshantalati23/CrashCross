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
const keyOf = (sid: string, name: string) => `${sid}:${name}`;

export function remember(sid: string, name: string, value: unknown) {
  values.set(keyOf(sid, name), value);
  listeners.forEach((listener) => listener());
}

export const recall = <T,>(sid: string, name: string) => values.get(keyOf(sid, name)) as T | undefined;

/** A mutable holder that lasts as long as the session, such as a handle on a request in flight. */
export function sessionRef<T>(sid: string, name: string) {
  const key = keyOf(sid, name);
  if (!values.has(key)) values.set(key, { current: null });
  return values.get(key) as { current: T | null };
}

export function useSessionState<T>(sid: string, name: string, initial: T) {
  const key = keyOf(sid, name);
  const [fallback] = useState(() => initial); // one stable object until something is stored
  const read = () => (values.has(key) ? values.get(key) : fallback) as T;
  const value = useSyncExternalStore(subscribe, read, read); // the same snapshot when rendered without a browser
  const set = useCallback((next: T | ((previous: T) => T)) => {
    const previous = (values.has(key) ? values.get(key) : fallback) as T;
    remember(sid, name, typeof next === 'function' ? (next as (p: T) => T)(previous) : next);
  }, [sid, name, key, fallback]);
  return [value, set] as const;
}

/** Forget everything about a session that was closed or replaced. */
export function forgetSessionState(sid: string) {
  for (const key of values.keys()) if (key.startsWith(keyOf(sid, ''))) values.delete(key);
}
