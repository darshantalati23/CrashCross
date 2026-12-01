import { api, ApiError, Health, SessionPayload } from './api';

export type WarmupStatus = 'idle' | 'loading' | 'ready' | 'error';

export interface WarmupSnapshot {
  status: WarmupStatus;
  health: Health | null;
  error: string | null;
  errorCode: string | null;
}

export interface WarmupController {
  getSnapshot: () => WarmupSnapshot;
  subscribe: (listener: () => void) => () => void;
  ensure: () => Promise<WarmupSnapshot>;
  retry: () => Promise<WarmupSnapshot>;
}

const INITIAL_SNAPSHOT: WarmupSnapshot = {
  status: 'idle',
  health: null,
  error: null,
  errorCode: null,
};

function isValidHealth(value: unknown): value is Health {
  return (
    !!value &&
    typeof value === 'object' &&
    (value as Health).status === 'ok' &&
    Boolean((value as Health).ai) &&
    Boolean((value as Health).limits)
  );
}

/**
 * Deduplicated readiness/warm-up controller so initial site navigation warms the
 * EDAgent backend once without blocking rendering or repeating requests across routes.
 */
export function createWarmupController(fetchHealth: () => Promise<Health>): WarmupController {
  let snapshot: WarmupSnapshot = INITIAL_SNAPSHOT;
  let inFlight: Promise<WarmupSnapshot> | null = null;
  let requestSeq = 0;
  const listeners = new Set<() => void>();

  const setSnapshot = (next: WarmupSnapshot) => {
    snapshot = next;
    listeners.forEach((listener) => listener());
  };

  const startRequest = (): Promise<WarmupSnapshot> => {
    if (inFlight) return inFlight;
    const reqId = ++requestSeq;
    setSnapshot({ status: 'loading', health: null, error: null, errorCode: null });

    const run = (async () => {
      try {
        const health = await fetchHealth();
        if (!isValidHealth(health)) {
          throw new ApiError(502, 'invalid_health', 'The EDAgent server returned an unexpected readiness response.');
        }
        if (requestSeq === reqId) inFlight = null;
        setSnapshot({ status: 'ready', health, error: null, errorCode: null });
      } catch (err) {
        if (requestSeq === reqId) inFlight = null;
        const errObj = err as { code?: unknown; message?: unknown } | null;
        const code =
          err instanceof ApiError
            ? err.code
            : typeof errObj?.code === 'string'
              ? errObj.code
              : 'network';
        const message =
          err instanceof ApiError
            ? err.message
            : typeof errObj?.message === 'string' && errObj.message
              ? errObj.message
              : 'The EDAgent server could not be reached.';
        setSnapshot({
          status: 'error',
          health: null,
          error: message,
          errorCode: code || 'error',
        });
      }
      return snapshot;
    })();

    inFlight = run;
    return run;
  };

  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    ensure: () => {
      if (inFlight) return inFlight;
      if (snapshot.status === 'ready' || snapshot.status === 'error') {
        return Promise.resolve(snapshot);
      }
      return startRequest();
    },
    retry: () => {
      if (inFlight) return inFlight;
      return startRequest();
    },
  };
}

const defaultWarmup = createWarmupController(() => api.health());

export const getWarmupSnapshot = defaultWarmup.getSnapshot;
export const subscribeWarmup = defaultWarmup.subscribe;
export const ensureEDAgentWarmup = defaultWarmup.ensure;
export const retryEDAgentWarmup = defaultWarmup.retry;

// Preserve active session payload across client-side route transitions without extra reloads.
let cachedSession: SessionPayload | null = null;
let cachedSessionCheckedAt = 0;

export function getCachedSession(sid: string | null): SessionPayload | null {
  if (!sid || !cachedSession || cachedSession.session_id !== sid) return null;
  return cachedSession;
}

export function getCachedSessionAgeMs(): number {
  return cachedSessionCheckedAt ? Date.now() - cachedSessionCheckedAt : Number.POSITIVE_INFINITY;
}

export function setCachedSession(session: SessionPayload | null): void {
  cachedSession = session;
  cachedSessionCheckedAt = session ? Date.now() : 0;
}
