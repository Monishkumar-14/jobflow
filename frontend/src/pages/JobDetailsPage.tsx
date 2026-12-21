import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  Pause,
  Play,
  RotateCcw,
  Square,
  Terminal,
  Trash2,
  Zap,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatDuration, formatUtcDate, priorityLabel } from '../lib/constants';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import {
  CardSkeleton,
  EmptyState,
  ErrorBanner,
  PageHeader,
  TableSkeleton,
} from '../components/Feedback';
import { LogViewerDrawer } from '../components/LogViewerDrawer';
import { PriorityBadge, StatusBadge } from '../components/StatusBadge';

export function JobDetailsPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { user } = useAuth();
  const { notify } = useToast();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const jobQuery = useQuery({
    queryKey: ['job', id],
    queryFn: () => api.jobs.get(id),
    enabled: Boolean(id),
  });

  const runsQuery = useQuery({
    queryKey: ['job-runs', 'job', id],
    queryFn: () => api.jobRuns.list({ job_id: id, limit: 50 }),
    enabled: Boolean(id),
    refetchInterval: 5000,
  });

  const schedulesQuery = useQuery({
    queryKey: ['schedules', 'job', id],
    queryFn: () => api.schedules.list({ job_id: id, limit: 25 }),
    enabled: Boolean(id),
  });

  const triggerMutation = useMutation({
    mutationFn: () => api.jobs.trigger(id),
    onSuccess: (run) => {
      notify(`Queued immediate run (${run.status}).`, 'success');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const toggleMutation = useMutation({
    mutationFn: (enabled: boolean) => api.jobs.update(id, { is_enabled: enabled }),
    onSuccess: (updated) => {
      notify(`Job ${updated.is_enabled ? 'enabled' : 'disabled'}.`, 'info');
      void qc.invalidateQueries({ queryKey: ['job', id] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.jobs.delete(id),
    onSuccess: () => {
      notify('Job deleted.', 'info');
      void qc.invalidateQueries({ queryKey: ['jobs'] });
      navigate('/jobs');
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const retryMutation = useMutation({
    mutationFn: (runId: string) => api.jobRuns.retry(runId),
    onSuccess: () => {
      notify('Job run queued for manual retry.', 'success');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const cancelMutation = useMutation({
    mutationFn: (runId: string) => api.jobRuns.cancel(runId),
    onSuccess: () => {
      notify('Job run cancelled.', 'info');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  if (jobQuery.isLoading) {
    return (
      <div className="space-y-4">
        <CardSkeleton />
        <TableSkeleton rows={5} />
      </div>
    );
  }

  if (jobQuery.isError || !jobQuery.data) {
    return (
      <ErrorBanner
        message={(jobQuery.error as Error)?.message ?? 'Job not found.'}
        onRetry={() => void jobQuery.refetch()}
      />
    );
  }

  const job = jobQuery.data;

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/jobs"
          className="mb-3 inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-brand-400"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to All Jobs
        </Link>
        <PageHeader
          title={job.name}
          description={job.description ?? 'No description provided.'}
          actions={
            user?.role !== 'viewer' ? (
              <>
                <button
                  type="button"
                  onClick={() => triggerMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500"
                >
                  <Zap className="h-4 w-4" /> Trigger Now
                </button>
                <button
                  type="button"
                  onClick={() => toggleMutation.mutate(!job.is_enabled)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-navy-700 bg-white dark:bg-navy-850 px-3 py-2 text-sm font-medium hover:bg-slate-50 dark:hover:bg-navy-800"
                >
                  {job.is_enabled ? (
                    <>
                      <Pause className="h-4 w-4" /> Pause
                    </>
                  ) : (
                    <>
                      <Play className="h-4 w-4" /> Enable
                    </>
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (window.confirm(`Delete job '${job.name}'?`)) deleteMutation.mutate();
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-2 text-sm font-medium text-rose-500 hover:bg-rose-500/10"
                >
                  <Trash2 className="h-4 w-4" /> Delete
                </button>
              </>
            ) : null
          }
        />
      </div>

      {/* Metadata Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white mb-4">
            Configuration
          </h2>
          <dl className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-sm">
            <div>
              <dt className="text-xs text-slate-500 dark:text-slate-400">Status</dt>
              <dd className="mt-1">
                <StatusBadge status={job.is_enabled ? job.status : 'paused'} />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500 dark:text-slate-400">Priority</dt>
              <dd className="mt-1">
                <PriorityBadge level={priorityLabel(job.priority)} value={job.priority} />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500 dark:text-slate-400">Job Type</dt>
              <dd className="mt-1 font-mono text-xs">{job.job_type}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500 dark:text-slate-400">Max Retries</dt>
              <dd className="mt-1 font-medium">{job.max_retries}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500 dark:text-slate-400">Retry Base Delay</dt>
              <dd className="mt-1 font-medium">{job.retry_delay_seconds}s</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500 dark:text-slate-400">Timeout</dt>
              <dd className="mt-1 font-medium">{job.timeout_seconds}s</dd>
            </div>
          </dl>
          <div className="mt-5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2">
              Validated Payload
            </h3>
            <pre className="rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-[#050a14] p-3 font-mono text-xs overflow-x-auto">
              {JSON.stringify(job.payload, null, 2)}
            </pre>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">Schedules</h2>
            <Link to="/schedules" className="text-xs text-brand-500 hover:text-brand-400">
              Manage →
            </Link>
          </div>
          {!schedulesQuery.data?.items.length ? (
            <p className="text-xs text-slate-500 dark:text-slate-400">
              No schedules attached yet. Trigger manually or configure a cron schedule.
            </p>
          ) : (
            <div className="space-y-3">
              {schedulesQuery.data.items.map((s) => (
                <div
                  key={s.id}
                  className="rounded-lg border border-slate-200 dark:border-navy-700/70 bg-slate-50 dark:bg-navy-900/60 p-3 text-xs space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold uppercase text-slate-700 dark:text-slate-200">
                      {s.schedule_type}
                    </span>
                    <StatusBadge status={s.status} />
                  </div>
                  {s.cron_expression ? (
                    <p className="font-mono text-brand-400">
                      {s.cron_expression} ({s.timezone})
                    </p>
                  ) : null}
                  <p className="text-slate-500 dark:text-slate-400">
                    Next: {formatUtcDate(s.next_run_at)}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Runs History */}
      <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
        <div className="border-b border-slate-200 dark:border-navy-700/70 px-5 py-4">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">Execution Runs</h2>
        </div>
        {runsQuery.isLoading ? (
          <TableSkeleton rows={4} />
        ) : !runsQuery.data?.items.length ? (
          <EmptyState
            title="No executions yet"
            description="Click 'Trigger Now' above to create the first run for this job."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500 dark:text-slate-400">
                <tr>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Attempt</th>
                  <th className="px-5 py-3">Duration</th>
                  <th className="px-5 py-3">Started (UTC)</th>
                  <th className="px-5 py-3">Error</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                {runsQuery.data.items.map((run) => (
                  <tr key={run.id} className="hover:bg-slate-50 dark:hover:bg-navy-800/40">
                    <td className="px-5 py-3">
                      <StatusBadge status={run.status} />
                    </td>
                    <td className="px-5 py-3">#{run.attempt}</td>
                    <td className="px-5 py-3 font-mono text-xs">
                      {formatDuration(run.duration_ms)}
                    </td>
                    <td className="px-5 py-3 font-mono text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                      {formatUtcDate(run.started_at)}
                    </td>
                    <td className="px-5 py-3 text-xs text-rose-400 max-w-xs truncate">
                      {run.error_message ?? '—'}
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => setSelectedRunId(run.id)}
                          className="rounded-md border border-slate-200 dark:border-navy-700 p-1.5 hover:bg-slate-100 dark:hover:bg-navy-700"
                          title="View logs"
                        >
                          <Terminal className="h-3.5 w-3.5" />
                        </button>
                        {user?.role !== 'viewer' &&
                        ['failed', 'timed_out', 'cancelled'].includes(run.status) ? (
                          <button
                            type="button"
                            onClick={() => retryMutation.mutate(run.id)}
                            className="rounded-md border border-brand-500/30 p-1.5 text-brand-500 hover:bg-brand-500/15"
                            title="Retry"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                          </button>
                        ) : null}
                        {user?.role !== 'viewer' &&
                        ['pending', 'queued', 'running', 'retrying'].includes(run.status) ? (
                          <button
                            type="button"
                            onClick={() => cancelMutation.mutate(run.id)}
                            className="rounded-md border border-rose-500/30 p-1.5 text-rose-500 hover:bg-rose-500/15"
                            title="Cancel"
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

      <LogViewerDrawer runId={selectedRunId} onClose={() => setSelectedRunId(null)} />
    </div>
  );
}
