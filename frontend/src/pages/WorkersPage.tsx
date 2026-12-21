import { useQuery } from '@tanstack/react-query';
import { Cpu, HeartPulse, RefreshCw, Server } from 'lucide-react';
import { api } from '../lib/api';
import { formatUtcDate } from '../lib/constants';
import { CardSkeleton, EmptyState, ErrorBanner, PageHeader } from '../components/Feedback';
import { StatusBadge } from '../components/StatusBadge';

export function WorkersPage() {
  const workersQuery = useQuery({
    queryKey: ['workers'],
    queryFn: () => api.workers.list({ limit: 100 }),
    refetchInterval: 5000,
  });

  const workers = workersQuery.data?.items ?? [];
  const onlineCount = workers.filter((w) => ['online', 'idle', 'busy'].includes(w.status)).length;
  const busyCount = workers.filter((w) => w.status === 'busy').length;
  const offlineCount = workers.filter((w) => w.status === 'offline').length;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Worker Management"
        description="Real-time Celery worker cluster registry, heartbeat freshness, queues, and capacity."
        actions={
          <button
            type="button"
            onClick={() => void workersQuery.refetch()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-navy-700 bg-white dark:bg-navy-850 px-3 py-2 text-sm font-medium hover:bg-slate-50 dark:hover:bg-navy-800"
          >
            <RefreshCw
              className={`h-4 w-4 ${workersQuery.isFetching ? 'animate-spin text-brand-400' : ''}`}
            />
            Refresh
          </button>
        }
      />

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {[
          { label: 'Registered Workers', value: workers.length, color: 'text-white' },
          { label: 'Healthy / Active', value: onlineCount, color: 'text-emerald-400' },
          { label: 'Currently Busy', value: busyCount, color: 'text-blue-400' },
          { label: 'Offline', value: offlineCount, color: 'text-rose-400' },
        ].map((stat) => (
          <div
            key={stat.label}
            className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4"
          >
            <span className="text-xs text-slate-500 dark:text-slate-400">{stat.label}</span>
            <p className={`mt-2 text-2xl font-bold ${stat.color}`}>{stat.value}</p>
          </div>
        ))}
      </div>

      {workersQuery.isError ? (
        <ErrorBanner
          message={(workersQuery.error as Error).message}
          onRetry={() => void workersQuery.refetch()}
        />
      ) : workersQuery.isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {Array.from({ length: 3 }).map((_, i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      ) : workers.length === 0 ? (
        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850">
          <EmptyState
            icon={Server}
            title="No workers registered"
            description="Start the Docker Compose stack (worker-1, worker-2, worker-3) to see live worker heartbeats."
          />
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {workers.map((w) => {
            const loadPct = Math.min(100, Math.round((w.active_tasks / Math.max(1, w.concurrency)) * 100));
            return (
              <div
                key={w.id}
                className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-5 space-y-4"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className="rounded-lg bg-brand-600/15 p-2 text-brand-400">
                      <Server className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <h3 className="text-sm font-semibold truncate">{w.name}</h3>
                      <p className="text-xs font-mono text-slate-500 truncate">{w.hostname}</p>
                    </div>
                  </div>
                  <StatusBadge status={w.status} />
                </div>

                <div>
                  <div className="flex items-center justify-between text-xs mb-1.5">
                    <span className="inline-flex items-center gap-1 text-slate-500">
                      <Cpu className="h-3.5 w-3.5" /> Load
                    </span>
                    <span className="font-mono font-medium">
                      {w.active_tasks} / {w.concurrency} tasks ({loadPct}%)
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-200 dark:bg-navy-950 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        loadPct >= 80 ? 'bg-amber-400' : 'bg-brand-500'
                      }`}
                      style={{ width: `${loadPct}%` }}
                    />
                  </div>
                </div>

                <div className="flex items-center justify-between text-xs border-t border-slate-200 dark:border-navy-700/60 pt-3">
                  <span className="inline-flex items-center gap-1.5 text-slate-500">
                    <HeartPulse className="h-3.5 w-3.5 text-emerald-400" />
                    Last heartbeat
                  </span>
                  <span className="font-mono">
                    {w.seconds_since_heartbeat !== null ? `${w.seconds_since_heartbeat}s ago` : 'Never'}
                  </span>
                </div>
                <p className="text-[11px] font-mono text-slate-500">
                  {formatUtcDate(w.last_heartbeat_at)}
                </p>

                <div>
                  <span className="text-[11px] uppercase tracking-wider text-slate-500 block mb-1.5">
                    Queues
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {w.queues.map((q) => (
                      <span
                        key={q}
                        className="rounded border border-brand-500/30 bg-brand-500/10 px-2 py-0.5 text-[11px] font-mono text-brand-400"
                      >
                        {q}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
