import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../lib/api';
import { shortId } from '../lib/constants';
import { CardSkeleton, EmptyState, ErrorBanner, PageHeader } from '../components/Feedback';

const TOOLTIP_STYLE = {
  backgroundColor: '#0b1426',
  borderColor: '#1e325c',
  borderRadius: '8px',
  color: '#f8fafc',
};

const BAR_COLORS = ['#3b82f6', '#10b981', '#8b5cf6', '#f59e0b', '#ec4899', '#06b6d4'];

export function AnalyticsPage() {
  const jobsQuery = useQuery({
    queryKey: ['jobs', 'analytics'],
    queryFn: () => api.jobs.list({ limit: 100 }),
  });
  const runsQuery = useQuery({
    queryKey: ['job-runs', 'analytics'],
    queryFn: () => api.jobRuns.list({ limit: 100 }),
  });
  const dlqQuery = useQuery({
    queryKey: ['dead-letter-jobs', 'analytics'],
    queryFn: () => api.recovery.deadLetters({ limit: 100 }),
  });

  const analytics = useMemo(() => {
    const jobs = jobsQuery.data?.items ?? [];
    const runs = runsQuery.data?.items ?? [];
    const dlq = dlqQuery.data?.items ?? [];

    const byTypeMap: Record<string, number> = {};
    jobs.forEach((j) => {
      byTypeMap[j.job_type] = (byTypeMap[j.job_type] ?? 0) + 1;
    });
    const jobsByType = Object.entries(byTypeMap).map(([name, count]) => ({ name, count }));

    const byPriorityMap: Record<string, number> = { critical: 0, high: 0, medium: 0, low: 0 };
    runs.forEach((r) => {
      byPriorityMap[r.priority_level] = (byPriorityMap[r.priority_level] ?? 0) + 1;
    });
    const runsByPriority = Object.entries(byPriorityMap).map(([name, count]) => ({ name, count }));

    const durationTrend = runs
      .filter((r) => r.duration_ms !== null)
      .slice(0, 20)
      .reverse()
      .map((r) => ({ run: shortId(r.id), duration_ms: Math.round(r.duration_ms ?? 0) }));

    const failureKindMap: Record<string, number> = {};
    dlq.forEach((d) => {
      failureKindMap[d.failure_kind] = (failureKindMap[d.failure_kind] ?? 0) + 1;
    });
    const failuresByKind = Object.entries(failureKindMap).map(([name, count]) => ({ name, count }));

    return { jobsByType, runsByPriority, durationTrend, failuresByKind };
  }, [jobsQuery.data, runsQuery.data, dlqQuery.data]);

  const anyError = jobsQuery.error || runsQuery.error || dlqQuery.error;
  const isLoading = jobsQuery.isLoading || runsQuery.isLoading || dlqQuery.isLoading;

  return (
    <div className="space-y-6">
      <PageHeader
        title="System Analytics"
        description="Real-time metrics computed directly from persisted jobs, runs, and dead-letter records."
      />

      {anyError ? <ErrorBanner message={(anyError as Error).message} /> : null}

      {isLoading ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {Array.from({ length: 4 }).map((_, i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
            <h2 className="text-sm font-semibold mb-4">Execution Duration Trend (ms)</h2>
            {analytics.durationTrend.length === 0 ? (
              <EmptyState title="No duration data" description="Complete some job runs to view trends." />
            ) : (
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={analytics.durationTrend}>
                    <XAxis dataKey="run" stroke="#64748b" fontSize={11} />
                    <YAxis stroke="#64748b" fontSize={11} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Area
                      type="monotone"
                      dataKey="duration_ms"
                      stroke="#3b82f6"
                      fill="#3b82f6"
                      fillOpacity={0.2}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
            <h2 className="text-sm font-semibold mb-4">Runs by Priority Level</h2>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={analytics.runsByPriority}>
                  <XAxis dataKey="name" stroke="#64748b" fontSize={11} />
                  <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Bar dataKey="count" radius={[4, 4, 0, 0]}>
                    {analytics.runsByPriority.map((entry, idx) => (
                      <Cell key={entry.name} fill={BAR_COLORS[idx % BAR_COLORS.length]} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
            <h2 className="text-sm font-semibold mb-4">Jobs by Allowlisted Type</h2>
            {analytics.jobsByType.length === 0 ? (
              <EmptyState title="No jobs created" description="Create jobs to view distribution by handler type." />
            ) : (
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={analytics.jobsByType} layout="vertical" margin={{ left: 30 }}>
                    <XAxis type="number" stroke="#64748b" fontSize={11} allowDecimals={false} />
                    <YAxis type="category" dataKey="name" stroke="#64748b" fontSize={11} width={110} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Bar dataKey="count" fill="#10b981" radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5">
            <h2 className="text-sm font-semibold mb-4">Dead-Letter Failures by Kind</h2>
            {analytics.failuresByKind.length === 0 ? (
              <EmptyState title="No dead-letter failures" description="All jobs are healthy with zero terminally failed DLQ items." />
            ) : (
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={analytics.failuresByKind}>
                    <XAxis dataKey="name" stroke="#64748b" fontSize={11} />
                    <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Bar dataKey="count" fill="#f43f5e" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
