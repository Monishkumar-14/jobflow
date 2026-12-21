import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { RotateCcw, Square, Terminal } from 'lucide-react';
import { api } from '../lib/api';
import { formatDuration, formatUtcDate, shortId } from '../lib/constants';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { EmptyState, ErrorBanner, PageHeader, TableSkeleton } from '../components/Feedback';
import { LogViewerDrawer } from '../components/LogViewerDrawer';
import { PriorityBadge, StatusBadge } from '../components/StatusBadge';

type TabKey = 'runs' | 'dlq' | 'recovery';

export function ExecutionsPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [tab, setTab] = useState<TabKey>('runs');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const jobsQuery = useQuery({
    queryKey: ['jobs', 'exec-lookup'],
    queryFn: () => api.jobs.list({ limit: 100 }),
  });

  const runsQuery = useQuery({
    queryKey: ['job-runs', 'executions', statusFilter],
    queryFn: () => api.jobRuns.list({ limit: 50, status: statusFilter || undefined }),
    enabled: tab === 'runs',
    refetchInterval: 5000,
  });

  const dlqQuery = useQuery({
    queryKey: ['dead-letter-jobs'],
    queryFn: () => api.recovery.deadLetters({ limit: 50 }),
    enabled: tab === 'dlq',
  });

  const recoveryQuery = useQuery({
    queryKey: ['recovery-events'],
    queryFn: () => api.recovery.events({ limit: 50 }),
    enabled: tab === 'recovery',
  });

  const retryRunMutation = useMutation({
    mutationFn: (id: string) => api.jobRuns.retry(id),
    onSuccess: () => {
      notify('Run queued for manual retry.', 'success');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
      void qc.invalidateQueries({ queryKey: ['dead-letter-jobs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const cancelRunMutation = useMutation({
    mutationFn: (id: string) => api.jobRuns.cancel(id),
    onSuccess: () => {
      notify('Run cancelled.', 'info');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const retryDlqMutation = useMutation({
    mutationFn: (id: string) => api.recovery.retryDeadLetter(id),
    onSuccess: () => {
      notify('Dead-letter job requeued.', 'success');
      void qc.invalidateQueries({ queryKey: ['dead-letter-jobs'] });
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const jobNameById = useMemo(() => {
    const map = new Map<string, string>();
    (jobsQuery.data?.items ?? []).forEach((j) => map.set(j.id, j.name));
    return map;
  }, [jobsQuery.data]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Execution History"
        description="Inspect job run lifecycles, structured execution logs, dead-letter queue, and recovery events."
        actions={
          tab === 'runs' ? (
            <select
              aria-label="Filter runs by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-slate-200 dark:border-navy-700 bg-white dark:bg-navy-850 px-3 py-2 text-sm"
            >
              <option value="">All statuses</option>
              <option value="pending">Pending</option>
              <option value="queued">Queued</option>
              <option value="running">Running</option>
              <option value="retrying">Retrying</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
              <option value="timed_out">Timed Out</option>
              <option value="cancelled">Cancelled</option>
            </select>
          ) : null
        }
      />

      <div className="flex gap-2 border-b border-slate-200 dark:border-navy-700/70">
        {(
          [
            { key: 'runs', label: 'Job Runs' },
            { key: 'dlq', label: 'Dead-Letter Queue' },
            { key: 'recovery', label: 'Recovery Events' },
          ] as Array<{ key: TabKey; label: string }>
        ).map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={`px-4 py-2.5 text-sm font-medium border-b-2 transition-colors ${
              tab === t.key
                ? 'border-brand-500 text-brand-500 dark:text-brand-400'
                : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'runs' ? (
        runsQuery.isError ? (
          <ErrorBanner message={(runsQuery.error as Error).message} onRetry={() => void runsQuery.refetch()} />
        ) : (
          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
            {runsQuery.isLoading ? (
              <TableSkeleton rows={6} />
            ) : !runsQuery.data?.items.length ? (
              <EmptyState title="No job runs match" description="Trigger a job or clear your status filter." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-5 py-3">Job</th>
                      <th className="px-5 py-3">Status</th>
                      <th className="px-5 py-3">Priority</th>
                      <th className="px-5 py-3">Attempt</th>
                      <th className="px-5 py-3">Duration</th>
                      <th className="px-5 py-3">Worker</th>
                      <th className="px-5 py-3">Started (UTC)</th>
                      <th className="px-5 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                    {runsQuery.data.items.map((run) => (
                      <tr key={run.id} className="hover:bg-slate-50 dark:hover:bg-navy-800/40">
                        <td className="px-5 py-3 font-medium">
                          {jobNameById.get(run.job_id) ?? shortId(run.job_id)}
                        </td>
                        <td className="px-5 py-3">
                          <StatusBadge status={run.status} />
                        </td>
                        <td className="px-5 py-3">
                          <PriorityBadge level={run.priority_level} />
                        </td>
                        <td className="px-5 py-3">#{run.attempt}</td>
                        <td className="px-5 py-3 font-mono text-xs">{formatDuration(run.duration_ms)}</td>
                        <td className="px-5 py-3 font-mono text-xs text-slate-500">{shortId(run.worker_id)}</td>
                        <td className="px-5 py-3 font-mono text-xs text-slate-500 whitespace-nowrap">
                          {formatUtcDate(run.started_at)}
                        </td>
                        <td className="px-5 py-3">
                          <div className="flex justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => setSelectedRunId(run.id)}
                              title="Open logs"
                              className="rounded-md border border-slate-200 dark:border-navy-700 p-1.5 hover:bg-slate-100 dark:hover:bg-navy-700"
                            >
                              <Terminal className="h-3.5 w-3.5" />
                            </button>
                            {user?.role !== 'viewer' && ['failed', 'timed_out', 'cancelled'].includes(run.status) ? (
                              <button
                                type="button"
                                onClick={() => retryRunMutation.mutate(run.id)}
                                title="Manual retry"
                                className="rounded-md border border-brand-500/30 p-1.5 text-brand-500 hover:bg-brand-500/15"
                              >
                                <RotateCcw className="h-3.5 w-3.5" />
                              </button>
                            ) : null}
                            {user?.role !== 'viewer' &&
                            ['pending', 'queued', 'running', 'retrying'].includes(run.status) ? (
                              <button
                                type="button"
                                onClick={() => cancelRunMutation.mutate(run.id)}
                                title="Cancel"
                                className="rounded-md border border-rose-500/30 p-1.5 text-rose-500 hover:bg-rose-500/15"
                              >
                                <Square className="h-3.5 w-3.5" />
                              </button>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      ) : null}

      {tab === 'dlq' ? (
        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
          {dlqQuery.isLoading ? (
            <TableSkeleton rows={4} />
          ) : !dlqQuery.data?.items.length ? (
            <EmptyState title="Dead-letter queue is empty" description="Terminally failed runs appear here for inspection and requeue." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Job</th>
                    <th className="px-5 py-3">Failure Kind</th>
                    <th className="px-5 py-3">Status</th>
                    <th className="px-5 py-3">Attempts</th>
                    <th className="px-5 py-3">Error</th>
                    <th className="px-5 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                  {dlqQuery.data.items.map((item) => (
                    <tr key={item.id}>
                      <td className="px-5 py-3 font-medium">
                        {jobNameById.get(item.job_id) ?? shortId(item.job_id)}
                      </td>
                      <td className="px-5 py-3 font-mono text-xs">{item.failure_kind}</td>
                      <td className="px-5 py-3">
                        <StatusBadge status={item.status} />
                      </td>
                      <td className="px-5 py-3">{item.attempts}</td>
                      <td className="px-5 py-3 text-xs text-rose-400 max-w-sm truncate">
                        {item.error_message ?? '—'}
                      </td>
                      <td className="px-5 py-3 text-right">
                        {user?.role !== 'viewer' && item.status === 'unresolved' ? (
                          <button
                            type="button"
                            onClick={() => retryDlqMutation.mutate(item.id)}
                            className="inline-flex items-center gap-1 rounded-md bg-brand-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-brand-500"
                          >
                            <RotateCcw className="h-3 w-3" /> Requeue
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      {tab === 'recovery' ? (
        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
          {recoveryQuery.isLoading ? (
            <TableSkeleton rows={5} />
          ) : !recoveryQuery.data?.items.length ? (
            <EmptyState title="No recovery events recorded" description="Automatic retries, crash recoveries, and duplicate delivery guards are logged here." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Event Type</th>
                    <th className="px-5 py-3">Job Run</th>
                    <th className="px-5 py-3">Attempt</th>
                    <th className="px-5 py-3">Reason</th>
                    <th className="px-5 py-3">Timestamp (UTC)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                  {recoveryQuery.data.items.map((ev) => (
                    <tr key={ev.id}>
                      <td className="px-5 py-3 font-mono text-xs text-brand-400">{ev.event_type}</td>
                      <td className="px-5 py-3 font-mono text-xs">{shortId(ev.job_run_id)}</td>
                      <td className="px-5 py-3">{ev.attempt ?? '—'}</td>
                      <td className="px-5 py-3 text-xs text-slate-400 max-w-md truncate">{ev.reason ?? '—'}</td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-500 whitespace-nowrap">
                        {formatUtcDate(ev.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      <LogViewerDrawer runId={selectedRunId} onClose={() => setSelectedRunId(null)} />
    </div>
  );
}
