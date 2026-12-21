import { PriorityLevel } from '../types/api';

const STATUS_MAP: Record<string, string> = {
  completed: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  succeeded: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  active: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  idle: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  online: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  healthy: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  connected: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
  requeued: 'bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/30',
  running: 'bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/30',
  busy: 'bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/30',
  queued: 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/30',
  pending: 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30',
  retrying: 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30',
  paused: 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30',
  draining: 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30',
  unresolved: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  failed: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  timed_out: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  error: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  offline: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  disconnected: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  degraded: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  blocked: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
  skipped: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
  cancelled: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
  disabled: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
  archived: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
  dismissed: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
};

const DOT_MAP: Record<string, string> = {
  completed: 'bg-emerald-400',
  succeeded: 'bg-emerald-400',
  active: 'bg-emerald-400',
  idle: 'bg-emerald-400',
  online: 'bg-emerald-400',
  running: 'bg-blue-400 animate-pulse',
  busy: 'bg-blue-400 animate-pulse',
  queued: 'bg-sky-400',
  pending: 'bg-amber-400',
  retrying: 'bg-amber-400 animate-pulse',
  paused: 'bg-amber-400',
  failed: 'bg-rose-400',
  timed_out: 'bg-rose-400',
  error: 'bg-rose-400',
  offline: 'bg-rose-400',
  unresolved: 'bg-rose-400',
};

export function StatusBadge({ status }: { status: string }) {
  const key = status.toLowerCase();
  const classes =
    STATUS_MAP[key] ?? 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30';
  const dot = DOT_MAP[key] ?? 'bg-slate-400';

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize whitespace-nowrap ${classes}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      {status.replace(/_/g, ' ')}
    </span>
  );
}

const PRIORITY_STYLES: Record<PriorityLevel, string> = {
  critical: 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30',
  high: 'bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30',
  medium: 'bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/30',
  low: 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30',
};

export function PriorityBadge({ level, value }: { level: PriorityLevel; value?: number }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-medium capitalize ${PRIORITY_STYLES[level]}`}
    >
      {level}
      {value !== undefined ? <span className="opacity-70">({value})</span> : null}
    </span>
  );
}
