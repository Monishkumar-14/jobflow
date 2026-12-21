import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Pause,
  Play,
  Plus,
  Search,
  Trash2,
  Zap,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatUtcDate, JOB_TYPE_OPTIONS, priorityLabel } from '../lib/constants';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { EmptyState, ErrorBanner, PageHeader, TableSkeleton } from '../components/Feedback';
import { PriorityBadge, StatusBadge } from '../components/StatusBadge';

const PAGE_SIZE = 10;

export function JobsPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [offset, setOffset] = useState(0);

  const query = useQuery({
    queryKey: ['jobs', { search, statusFilter, typeFilter, offset }],
    queryFn: () =>
      api.jobs.list({
        limit: PAGE_SIZE,
        offset,
        search: search || undefined,
        status: statusFilter || undefined,
        job_type: typeFilter || undefined,
      }),
  });

  const triggerMutation = useMutation({
    mutationFn: (id: string) => api.jobs.trigger(id),
    onSuccess: (run) => {
      notify(`Triggered immediate run (${run.status}).`, 'success');
      void qc.invalidateQueries({ queryKey: ['job-runs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, is_enabled }: { id: string; is_enabled: boolean }) =>
      api.jobs.update(id, { is_enabled }),
    onSuccess: (job) => {
      notify(`Job '${job.name}' ${job.is_enabled ? 'enabled' : 'paused'}.`, 'info');
      void qc.invalidateQueries({ queryKey: ['jobs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.jobs.delete(id),
    onSuccess: () => {
      notify('Job deleted.', 'info');
      void qc.invalidateQueries({ queryKey: ['jobs'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const total = query.data?.pagination.total ?? 0;

  return (
    <div>
      <PageHeader
        title="All Jobs"
        description="Search, filter, trigger, pause, and manage allowlisted JobFlow definitions."
        actions={
          user?.role !== 'viewer' ? (
            <Link
              to="/jobs/new"
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500"
            >
              <Plus className="h-4 w-4" />
              Create Job
            </Link>
          ) : null
        }
      />

      {/* Filter toolbar */}
      <div className="mb-4 grid grid-cols-1 sm:grid-cols-4 gap-3 rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4">
        <div className="sm:col-span-2 relative">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            placeholder="Search jobs by name or description..."
            className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 pl-9 pr-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
          />
        </div>
        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setOffset(0);
          }}
          className="rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="paused">Paused</option>
          <option value="archived">Archived</option>
        </select>
        <select
          aria-label="Filter by job type"
          value={typeFilter}
          onChange={(e) => {
            setTypeFilter(e.target.value);
            setOffset(0);
          }}
          className="rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
        >
          <option value="">All job types</option>
          {JOB_TYPE_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      {query.isError ? (
        <ErrorBanner
          message={(query.error as Error).message}
          onRetry={() => void query.refetch()}
        />
      ) : (
        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
          {query.isLoading ? (
            <TableSkeleton rows={6} />
          ) : !query.data?.items.length ? (
            <EmptyState
              title="No jobs found"
              description="Adjust your filters or create your first allowlisted job definition."
              action={
                user?.role !== 'viewer' ? (
                  <Link
                    to="/jobs/new"
                    className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500"
                  >
                    <Plus className="h-4 w-4" />
                    Create Job
                  </Link>
                ) : undefined
              }
            />
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    <tr>
                      <th className="px-5 py-3">Name</th>
                      <th className="px-5 py-3">Type</th>
                      <th className="px-5 py-3">Status</th>
                      <th className="px-5 py-3">Priority</th>
                      <th className="px-5 py-3">Retries</th>
                      <th className="px-5 py-3">Updated</th>
                      <th className="px-5 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                    {query.data.items.map((job) => (
                      <tr key={job.id} className="hover:bg-slate-50 dark:hover:bg-navy-800/40">
                        <td className="px-5 py-3">
                          <Link
                            to={`/jobs/${job.id}`}
                            className="font-semibold text-slate-900 dark:text-white hover:text-brand-400"
                          >
                            {job.name}
                          </Link>
                          {job.description ? (
                            <p className="text-xs text-slate-500 dark:text-slate-400 line-clamp-1">
                              {job.description}
                            </p>
                          ) : null}
                        </td>
                        <td className="px-5 py-3 font-mono text-xs text-slate-600 dark:text-slate-300">
                          {job.job_type}
                        </td>
                        <td className="px-5 py-3">
                          <StatusBadge status={job.is_enabled ? job.status : 'paused'} />
                        </td>
                        <td className="px-5 py-3">
                          <PriorityBadge level={priorityLabel(job.priority)} value={job.priority} />
                        </td>
                        <td className="px-5 py-3 text-xs text-slate-600 dark:text-slate-300">
                          {job.max_retries} × {job.retry_delay_seconds}s
                        </td>
                        <td className="px-5 py-3 font-mono text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                          {formatUtcDate(job.updated_at)}
                        </td>
                        <td className="px-5 py-3">
                          <div className="flex items-center justify-end gap-1.5">
                            {user?.role !== 'viewer' ? (
                              <>
                                <button
                                  type="button"
                                  onClick={() => triggerMutation.mutate(job.id)}
                                  title="Trigger now"
                                  className="rounded-md border border-emerald-500/30 p-1.5 text-emerald-500 hover:bg-emerald-500/15"
                                >
                                  <Zap className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    toggleMutation.mutate({
                                      id: job.id,
                                      is_enabled: !job.is_enabled,
                                    })
                                  }
                                  title={job.is_enabled ? 'Disable job' : 'Enable job'}
                                  className="rounded-md border border-amber-500/30 p-1.5 text-amber-500 hover:bg-amber-500/15"
                                >
                                  {job.is_enabled ? (
                                    <Pause className="h-3.5 w-3.5" />
                                  ) : (
                                    <Play className="h-3.5 w-3.5" />
                                  )}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    if (window.confirm(`Delete job '${job.name}'?`)) {
                                      deleteMutation.mutate(job.id);
                                    }
                                  }}
                                  title="Delete job"
                                  className="rounded-md border border-rose-500/30 p-1.5 text-rose-500 hover:bg-rose-500/15"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </>
                            ) : null}
                            <Link
                              to={`/jobs/${job.id}`}
                              title="Job details"
                              className="rounded-md border border-slate-200 dark:border-navy-700 p-1.5 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-navy-700"
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                            </Link>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="flex items-center justify-between border-t border-slate-200 dark:border-navy-700/70 px-5 py-3 text-xs text-slate-500 dark:text-slate-400">
                <span>
                  Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 dark:border-navy-700 px-2.5 py-1 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-navy-800"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" /> Prev
                  </button>
                  <button
                    type="button"
                    disabled={offset + PAGE_SIZE >= total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 dark:border-navy-700 px-2.5 py-1 disabled:opacity-40 hover:bg-slate-100 dark:hover:bg-navy-800"
                  >
                    Next <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
