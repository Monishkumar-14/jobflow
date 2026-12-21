import { useCallback, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  CheckCircle2,
  Clock,
  Layers,
  Plus,
  Radio,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldAlert,
  Square,
  Terminal,
  TrendingUp,
  XCircle,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../lib/api';
import { formatDuration, formatUtcDate, shortId } from '../lib/constants';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { useSSEStream } from '../hooks/useSSEStream';
import { MetricsSummary } from '../types/api';
import {
  CardSkeleton,
  EmptyState,
  ErrorBanner,
  PageHeader,
  TableSkeleton,
} from '../components/Feedback';
import { LogViewerDrawer } from '../components/LogViewerDrawer';
import { PriorityBadge, StatusBadge } from '../components/StatusBadge';

const PIE_COLORS: Record<string, string> = {
  completed: '#10b981',
  succeeded: '#10b981',
  running: '#3b82f6',
  queued: '#38bdf8',
  pending: '#f59e0b',
  retrying: '#eab308',
  failed: '#f43f5e',
  timed_out: '#e11d48',
  cancelled: '#64748b',
};

export function DashboardOverviewPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [liveMetrics, setLiveMetrics] = useState<MetricsSummary | null>(null);

  const metricsQuery = useQuery({
    queryKey: ['metrics-summary'],
    queryFn: api.metrics.summary,
  });

  const handleSSE = useCallback((event: string, data: unknown) => {
    if (event === 'metrics') {
      setLiveMetrics(data as MetricsSummary);
    }
  }, []);

  const streamState = useSSEStream('/api/v1/stream/events', handleSSE);

  const jobsQuery = useQuery({
    queryKey: ['jobs', 'overview'],
    queryFn: () => api.jobs.list({ limit: 100 }),
  });

  const runsQuery = useQuery({
    queryKey: ['job-runs', 'overview'],
    queryFn: () => api.jobRuns.list({ limit: 20 }),
    refetchInterval: 8000,
  });

  const retryMutation = useMutation({
    mutationFn: (runId: string) => api.jobRuns.retry(runId),
    onSuccess: () => {
      notify('Job run queued for retry.', 'success');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
      void qc.invalidateQueries({ queryKey: ['metrics-summary'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const cancelMutation = useMutation({
    mutationFn: (runId: string) => api.jobRuns.cancel(runId),
    onSuccess: () => {
      notify('Job run cancelled.', 'info');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
      void qc.invalidateQueries({ queryKey: ['metrics-summary'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const summary = liveMetrics ?? metricsQuery.data;

  const pieData = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.status_counts).map(([name, value]) => ({ name, value }));
  }, [summary]);

  const queueBars = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.queue_backlog.by_priority).map(([queue, count]) => ({
      queue,
      count,
    }));
  }, [summary]);

  const jobNameById = useMemo(() => {
    const map = new Map<string, string>();
    (jobsQuery.data?.items ?? []).forEach((j) => map.set(j.id, j.name));
    return map;
  }, [jobsQuery.data]);

  const activeWorkers = summary
    ? summary.workers.online + summary.workers.idle + summary.workers.busy
    : 0;

  const kpis = summary
    ? [
        { label: 'Total Jobs', value: summary.total_jobs, icon: Layers, accent: 'text-brand-400' },
        { label: 'Running Jobs', value: summary.running_runs, icon: Activity, accent: 'text-sky-400' },
        { label: 'Completed Jobs', value: summary.completed_runs, icon: CheckCircle2, accent: 'text-emerald-400' },
        { label: 'Failed Jobs', value: summary.failed_runs, icon: XCircle, accent: 'text-rose-400' },
        {
          label: 'Active Workers',
          value: `${activeWorkers} / ${summary.workers.total}`,
          icon: Server,
          accent: 'text-indigo-400',
        },
        {
          label: 'Success Rate',
          value: `${summary.success_rate_pct}%`,
          icon: TrendingUp,
          accent: 'text-emerald-400',
        },
        {
          label: 'Avg Duration',
          value: formatDuration(summary.avg_duration_ms),
          icon: Clock,
          accent: 'text-amber-400',
        },
      ]
    : [];

  return (
    <div>
      <PageHeader
        title="Dashboard Overview"
        description="Live control-plane telemetry streamed over authenticated Server-Sent Events."
        actions={
          <>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium ${
                streamState === 'live'
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
                  : streamState === 'reconnecting'
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-400'
                    : 'border-slate-500/30 bg-slate-500/10 text-slate-400'
              }`}
            >
              <Radio className={`h-3.5 w-3.5 ${streamState === 'live' ? 'animate-pulse' : ''}`} />
              {streamState === 'live' ? 'Live SSE' : streamState}
            </span>
            <button
              type="button"
              onClick={() => {
                void metricsQuery.refetch();
                void jobsQuery.refetch();
                void runsQuery.refetch();
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-navy-700 bg-white dark:bg-navy-850 px-3 py-2 text-sm font-medium hover:bg-slate-50 dark:hover:bg-navy-800"
            >
              <RefreshCw
                className={`h-4 w-4 ${metricsQuery.isFetching ? 'animate-spin text-brand-400' : ''}`}
              />
              Refresh
            </button>
            {user?.role !== 'viewer' ? (
              <Link
                to="/jobs/new"
                className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500 transition-colors"
              >
                <Plus className="h-4 w-4" />
                Create Job
              </Link>
            ) : null}
          </>
        }
      />

      {metricsQuery.isError && !liveMetrics ? (
        <div className="mb-6">
          <ErrorBanner
            message={(metricsQuery.error as Error).message}
            onRetry={() => void metricsQuery.refetch()}
          />
        </div>
      ) : null}

      <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-7 gap-4 mb-5">
        {!summary
          ? Array.from({ length: 7 }).map((_, i) => <CardSkeleton key={i} />)
          : kpis.map(({ label, value, icon: Icon, accent }) => (
              <div
                key={label}
                className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4 shadow-sm"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    {label}
                  </span>
                  <Icon className={`h-4 w-4 ${accent}`} />
                </div>
                <p className="mt-2.5 text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
                  {value}
                </p>
              </div>
            ))}
      </div>

      {summary ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4">
            <span className="text-xs text-slate-500">Queue Backlog</span>
            <p className="mt-1 text-xl font-semibold">
              {summary.queue_backlog.total}{' '}
              <span className="text-xs font-normal text-slate-400">
                (outbox: {summary.queue_backlog.outbox_pending})
              </span>
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4">
            <span className="text-xs text-slate-500">Throughput (1h / 24h)</span>
            <p className="mt-1 text-xl font-semibold">
              {summary.throughput.completed_last_1h}{' '}
              <span className="text-xs font-normal text-slate-400">
                / {summary.throughput.completed_last_24h} ({summary.throughput.runs_per_minute_1h}/min)
              </span>
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4">
            <span className="text-xs text-slate-500">Failure Rate / Retrying</span>
            <p className="mt-1 text-xl font-semibold text-rose-400">
              {summary.failure_rate_pct}%{' '}
              <span className="text-xs font-normal text-amber-400">
                ({summary.retrying_runs} retrying)
              </span>
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4">
            <div className="flex items-center justify-between">
              <span className="text-xs text-slate-500">DLQ / Recovery Events</span>
              <ShieldAlert className="h-4 w-4 text-amber-400" />
            </div>
            <p className="mt-1 text-xl font-semibold">
              {summary.recovery.dead_letter_unresolved}{' '}
              <span className="text-xs font-normal text-slate-400">
                / {summary.recovery.total_events} events
              </span>
            </p>
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white mb-4">
            Run Status Distribution
          </h2>
          {pieData.length === 0 ? (
            <EmptyState
              title="No runs yet"
              description="Trigger a job or schedule to populate live status metrics."
            />
          ) : (
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={pieData}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={55}
                    outerRadius={88}
                    paddingAngle={3}
                  >
                    {pieData.map((entry) => (
                      <Cell key={entry.name} fill={PIE_COLORS[entry.name] ?? '#64748b'} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0b1426',
                      borderColor: '#1e325c',
                      borderRadius: '8px',
                      color: '#f8fafc',
                    }}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white mb-4">
            Queue Backlog by Priority
          </h2>
          <div className="h-60">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={queueBars}>
                <XAxis dataKey="queue" stroke="#64748b" fontSize={11} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0b1426',
                    borderColor: '#1e325c',
                    borderRadius: '8px',
                    color: '#f8fafc',
                  }}
                />
                <Bar dataKey="count" fill="#3b82f6" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-200 dark:border-navy-700/70 px-5 py-4">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Recent Executions
          </h2>
          <Link to="/executions" className="text-xs font-medium text-brand-500 hover:text-brand-400">
            View all →
          </Link>
        </div>

        {runsQuery.isLoading ? (
          <TableSkeleton rows={5} />
        ) : !(runsQuery.data?.items.length ?? 0) ? (
          <EmptyState
            title="No executions recorded"
            description="Create a job and trigger it to watch live SSE logs and metrics."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500 dark:text-slate-400">
                <tr>
                  <th className="px-5 py-3">Job</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Priority</th>
                  <th className="px-5 py-3">Attempt</th>
                  <th className="px-5 py-3">Duration</th>
                  <th className="px-5 py-3">Created (UTC)</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                {runsQuery.data!.items.slice(0, 8).map((run) => (
                  <tr key={run.id} className="hover:bg-slate-50 dark:hover:bg-navy-800/40">
                    <td className="px-5 py-3 font-medium">
                      <Link
                        to={`/jobs/${run.job_id}`}
                        className="text-slate-900 dark:text-white hover:text-brand-400"
                      >
                        {jobNameById.get(run.job_id) ?? shortId(run.job_id)}
                      </Link>
                    </td>
                    <td className="px-5 py-3">
                      <StatusBadge status={run.status} />
                    </td>
                    <td className="px-5 py-3">
                      <PriorityBadge level={run.priority_level} />
                    </td>
                    <td className="px-5 py-3 text-slate-600 dark:text-slate-300">#{run.attempt}</td>
                    <td className="px-5 py-3 font-mono text-xs text-slate-600 dark:text-slate-300">
                      {formatDuration(run.duration_ms)}
                    </td>
                    <td className="px-5 py-3 font-mono text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                      {formatUtcDate(run.created_at)}
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => setSelectedRunId(run.id)}
                          title="Stream live logs"
                          className="rounded-md border border-slate-200 dark:border-navy-700 p-1.5 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-navy-700"
                        >
                          <Terminal className="h-3.5 w-3.5" />
                        </button>
                        {user?.role !== 'viewer' &&
                        ['failed', 'timed_out', 'cancelled'].includes(run.status) ? (
                          <button
                            type="button"
                            onClick={() => retryMutation.mutate(run.id)}
                            title="Retry run"
                            className="rounded-md border border-brand-500/30 p-1.5 text-brand-500 hover:bg-brand-500/15"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                          </button>
                        ) : null}
                        {user?.role !== 'viewer' &&
                        ['pending', 'queued', 'running', 'retrying'].includes(run.status) ? (
                          <button
                            type="button"
                            onClick={() => cancelMutation.mutate(run.id)}
                            title="Cancel run"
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

      <LogViewerDrawer runId={selectedRunId} onClose={() => setSelectedRunId(null)} />
    </div>
  );
}
