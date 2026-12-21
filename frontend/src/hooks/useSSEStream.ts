import { useEffect, useRef, useState } from 'react';
import { tokenStore } from '../lib/api';
import { IS_DEMO_MODE } from '../lib/demoData';

export type StreamConnectionState = 'connecting' | 'live' | 'reconnecting' | 'closed';

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? '';

/**
 * Authenticated fetch-based Server-Sent Events (SSE) hook.
 * Uses Authorization header (never leaks JWT tokens in query strings)
 * and automatically reconnects with exponential backoff on transient drops.
 */
export function useSSEStream(
  path: string | null,
  onEvent: (event: string, data: unknown) => void,
): StreamConnectionState {
  const [state, setState] = useState<StreamConnectionState>(path ? 'connecting' : 'closed');
  const handlerRef = useRef(onEvent);
  handlerRef.current = onEvent;

  useEffect(() => {
    if (!path || IS_DEMO_MODE) {
      setState('closed');
      return;
    }

    let cancelled = false;
    let attempt = 0;
    let retryTimer: number | null = null;
    let controller: AbortController | null = null;

    const connect = async () => {
      if (cancelled) return;
      const token = tokenStore.getAccess();
      if (!token) {
        setState('closed');
        return;
      }

      controller = new AbortController();
      setState(attempt === 0 ? 'connecting' : 'reconnecting');

      try {
        const res = await fetch(`${API_BASE}${path}`, {
          method: 'GET',
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        });

        if (!res.ok || !res.body) {
          throw new Error(`Stream HTTP ${res.status}`);
        }

        attempt = 0;
        setState('live');

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (!cancelled) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const blocks = buffer.split('\n\n');
          buffer = blocks.pop() ?? '';

          for (const block of blocks) {
            if (!block.trim()) continue;
            let eventName = 'message';
            const dataLines: string[] = [];
            for (const line of block.split('\n')) {
              if (line.startsWith('event:')) {
                eventName = line.slice(6).trim();
              } else if (line.startsWith('data:')) {
                dataLines.push(line.slice(5).trim());
              }
            }
            if (dataLines.length > 0) {
              try {
                const parsed: unknown = JSON.parse(dataLines.join('\n'));
                handlerRef.current(eventName, parsed);
                if (eventName === 'done') {
                  setState('closed');
                  return;
                }
              } catch {
                // Ignore malformed partial frame
              }
            }
          }
        }
      } catch (err) {
        if (cancelled || (err instanceof DOMException && err.name === 'AbortError')) {
          return;
        }
      }

      if (!cancelled) {
        attempt += 1;
        const delayMs = Math.min(15000, 1000 * 2 ** Math.min(attempt, 4));
        setState('reconnecting');
        retryTimer = window.setTimeout(() => void connect(), delayMs);
      }
    };

    void connect();

    return () => {
      cancelled = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      controller?.abort();
    };
  }, [path]);

  return state;
}
