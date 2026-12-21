import { useCallback, useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Radio, RefreshCw, Terminal, X } from 'lucide-react';
import { api } from '../lib/api';
import { formatDuration, formatUtcDate, shortId } from '../lib/constants';
import { useSSEStream } from '../hooks/useSSEStream';
import { ExecutionLog } from '../types/api';
import { EmptyState, ErrorBanner, TableSkeleton } from './Feedback';
import { StatusBadge } from './StatusBadge';

const LOG_LEVEL_COLOR: Record<string, string> = {
  debug: 'text-slate-400',
  info: 'text-sky-400',
  warning: 'text-amber-400',
  error: 'text-rose-400',
  critical: 'text-rose-300 font-semibold',
};

export function LogViewerDrawer({
  runId,
  onClose,
}: {
  runId: string | null;
  onClose: () => void;
}) {
  const [streamLogs, setStreamLogs] = useState<ExecutionLog[]>([]);
  const [liveStatus, setLiveStatus] = useState<string | null>(null);

  useEffect(() => {
    setStreamLogs([]);
    setLiveStatus(null);
  }, [runId]);

  const runQuery = useQuery({
    queryKey: ['job-run', runId],
    queryFn: () => api.jobRuns.get(runId!),
    enabled: Boolean(runId),
  });

  const handleStreamEvent = useCallback(
    (event: string, data: unknown) => {
      if (event === 'log') {
        const entry = data as ExecutionLog;
        setStreamLogs((prev) => (prev.some((l) => l.id === entry.id) ? prev : [...prev, entry]));
      } else if (event === 'status') {
        const payload = data as { status?: string };
        if (payload.status) setLiveStatus(payload.status);
      } else if (event === 'done') {
        const payload = data as { status?: string };
        if (payload.status) setLiveStatus(payload.status);
        void runQuery.refetch();
      }
    },
    [runQuery],
  );

  const streamState = useSSEStream(
    runId ? `/api/v1/stream/job-runs/${runId}/logs` : null,
    handleStreamEvent,
  );

  if (!runId) return null;
  const run = runQuery.data;
  const displayedStatus = liveStatus ?? run?.status ?? 'pending';

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50 backdrop-blur-sm">
      <div
        role="dialog"
        aria-label="Execution logs"
        className="flex h-full w-full max-w-2xl flex-col border-l border-slate-200 dark:border-navy-700 bg-white dark:bg-navy-900 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-slate-200 dark:border-navy-700 px-5 py-4">
          <div className="flex items-center gap-2.5 min-w-0">
            <Terminal className="h-5 w-5 text-brand-500 shrink-0" />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-slate-900 dark:text-white truncate">
                  Live Logs · {shortId(runId)}
                </h2>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    streamState === 'live'
                      ? 'bg-emerald-500/15 text-emerald-400'
                      : streamState === 'reconnecting'
                        ? 'bg-amber-500/15 text-amber-400'
                        : 'bg-slate-500/15 text-slate-400'
                  }`}
                >
                  <Radio className={`h-2.5 w-2.5 ${streamState === 'live' ? 'animate-pulse' : ''}`} />
                  {streamState}
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 font-mono truncate">
                {runId}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void runQuery.refetch()}
              className="rounded-lg border border-slate-200 dark:border-navy-700 p-2 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-navy-800"
              aria-label="Refresh run metadata"
            >
              <RefreshCw className={`h-4 w-4 ${runQuery.isFetching ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 dark:border-navy-700 p-2 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-navy-800"
              aria-label="Close logs drawer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {run ? (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 border-b border-slate-200 dark:border-navy-700 px-5 py-3 text-xs bg-slate-50 dark:bg-navy-950/60">
            <div>
              <span className="text-slate-500 dark:text-slate-400 block">Status</span>
              <div className="mt-1">
                <StatusBadge status={displayedStatus} />
              </div>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400 block">Attempt</span>
              <span className="mt-1 block font-medium text-slate-900 dark:text-white">
                #{run.attempt}
              </span>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400 block">Duration</span>
              <span className="mt-1 block font-medium text-slate-900 dark:text-white">
                {formatDuration(run.duration_ms)}
              </span>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400 block">Worker</span>
              <span className="mt-1 block font-mono text-slate-900 dark:text-white">
                {shortId(run.worker_id)}
              </span>
            </div>
          </div>
        ) : null}

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {run?.error_message ? <ErrorBanner message={run.error_message} /> : null}

          {runQuery.isLoading && streamLogs.length === 0 ? (
            <TableSkeleton rows={6} />
          ) : streamLogs.length === 0 ? (
            <EmptyState
              icon={Terminal}
              title="Waiting for execution logs"
              description="Logs stream live over SSE as soon as a worker begins executing this run."
            />
          ) : (
            <div className="rounded-lg border border-navy-700 bg-[#050a14] p-3 font-mono text-xs space-y-2 overflow-x-auto">
              {streamLogs.map((log) => (
                <div
                  key={log.id}
                  className="leading-relaxed border-b border-navy-800/60 pb-2 last:border-b-0 last:pb-0"
                >
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="text-slate-500 shrink-0">{formatUtcDate(log.created_at)}</span>
                    <span
                      className={`uppercase shrink-0 ${LOG_LEVEL_COLOR[log.level] ?? 'text-slate-300'}`}
                    >
                      [{log.level}]
                    </span>
                    <span className="text-slate-200">{log.message}</span>
                  </div>
                  {Object.keys(log.metadata_json ?? {}).length > 0 ? (
                    <pre className="mt-1 ml-2 text-[11px] text-slate-400 whitespace-pre-wrap break-all">
                      {JSON.stringify(log.metadata_json)}
                    </pre>
                  ) : null}
                </div>
              ))}
            </div>
          )}

          {run?.result ? (
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Execution Result
              </h3>
              <pre className="rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-[#050a14] p-3 font-mono text-xs text-slate-800 dark:text-emerald-300 overflow-x-auto">
                {JSON.stringify(run.result, null, 2)}
              </pre>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
