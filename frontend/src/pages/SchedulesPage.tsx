import React, { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarClock, Pause, Play, Plus, Power, PowerOff, Trash2 } from 'lucide-react';
import { api } from '../lib/api';
import {
  COMMON_TIMEZONES,
  CRON_PRESETS,
  formatUtcDate,
  PRIORITY_OPTIONS,
  shortId,
} from '../lib/constants';
import { MisfirePolicy, PriorityLevel, ScheduleType } from '../types/api';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { EmptyState, ErrorBanner, PageHeader, TableSkeleton } from '../components/Feedback';
import { PriorityBadge, StatusBadge } from '../components/StatusBadge';

export function SchedulesPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [showForm, setShowForm] = useState(false);
  const [jobId, setJobId] = useState('');
  const [scheduleType, setScheduleType] = useState<ScheduleType>('cron');
  const [cronExpression, setCronExpression] = useState('0 9 * * 1-5');
  const [runAt, setRunAt] = useState('');
  const [timezone, setTimezone] = useState('UTC');
  const [priorityLevel, setPriorityLevel] = useState<PriorityLevel>('medium');
  const [misfirePolicy, setMisfirePolicy] = useState<MisfirePolicy>('skip');
  const [graceSeconds, setGraceSeconds] = useState(60);

  const jobsQuery = useQuery({
    queryKey: ['jobs', 'all-for-schedules'],
    queryFn: () => api.jobs.list({ limit: 100 }),
  });

  const schedulesQuery = useQuery({
    queryKey: ['schedules', 'list'],
    queryFn: () => api.schedules.list({ limit: 100 }),
    refetchInterval: 10000,
  });

  const jobNameById = useMemo(() => {
    const map = new Map<string, string>();
    (jobsQuery.data?.items ?? []).forEach((j) => map.set(j.id, j.name));
    return map;
  }, [jobsQuery.data]);

  const createMutation = useMutation({
    mutationFn: api.schedules.create,
    onSuccess: () => {
      notify('Schedule created.', 'success');
      setShowForm(false);
      void qc.invalidateQueries({ queryKey: ['schedules'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const actionMutation = useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'enable' | 'disable' | 'pause' | 'resume' }) =>
      api.schedules.action(id, action),
    onSuccess: (_s, vars) => {
      notify(`Schedule ${vars.action}d.`, 'info');
      void qc.invalidateQueries({ queryKey: ['schedules'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.schedules.delete(id),
    onSuccess: () => {
      notify('Schedule deleted.', 'info');
      void qc.invalidateQueries({ queryKey: ['schedules'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    const targetJobId = jobId || jobsQuery.data?.items[0]?.id;
    if (!targetJobId) {
      notify('Create a job first before adding a schedule.', 'error');
      return;
    }
    createMutation.mutate({
      job_id: targetJobId,
      schedule_type: scheduleType,
      cron_expression: scheduleType === 'cron' ? cronExpression.trim() : null,
      run_at: scheduleType === 'once' ? runAt : null,
      timezone,
      priority_level: priorityLevel,
      misfire_policy: misfirePolicy,
      misfire_grace_seconds: graceSeconds,
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Schedule Management"
        description="Configure cron, one-time, and immediate schedules with UTC conversion and misfire policies."
        actions={
          user?.role !== 'viewer' ? (
            <button
              type="button"
              onClick={() => setShowForm((s) => !s)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500"
            >
              <Plus className="h-4 w-4" />
              {showForm ? 'Close Form' : 'New Schedule'}
            </button>
          ) : null
        }
      />

      {showForm ? (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-brand-500/30 bg-white dark:bg-navy-850 p-6 space-y-4"
        >
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">Create Schedule</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            <div>
              <label htmlFor="sched-job" className="block text-xs font-medium text-slate-500 mb-1">
                Job
              </label>
              <select
                id="sched-job"
                value={jobId || jobsQuery.data?.items[0]?.id || ''}
                onChange={(e) => setJobId(e.target.value)}
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              >
                {(jobsQuery.data?.items ?? []).map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="sched-type" className="block text-xs font-medium text-slate-500 mb-1">
                Type
              </label>
              <select
                id="sched-type"
                value={scheduleType}
                onChange={(e) => setScheduleType(e.target.value as ScheduleType)}
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              >
                <option value="cron">Recurring Cron</option>
                <option value="once">One-Time</option>
                <option value="immediate">Immediate</option>
              </select>
            </div>
            <div>
              <label htmlFor="sched-tz" className="block text-xs font-medium text-slate-500 mb-1">
                Timezone
              </label>
              <select
                id="sched-tz"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              >
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>

            {scheduleType === 'cron' ? (
              <div className="sm:col-span-2">
                <label htmlFor="sched-cron" className="block text-xs font-medium text-slate-500 mb-1">
                  Cron expression (5 fields: min hour day month dow)
                </label>
                <input
                  id="sched-cron"
                  required
                  value={cronExpression}
                  onChange={(e) => setCronExpression(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 font-mono text-sm"
                />
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {CRON_PRESETS.map((preset) => (
                    <button
                      key={preset.expr}
                      type="button"
                      onClick={() => setCronExpression(preset.expr)}
                      className="rounded border border-slate-200 dark:border-navy-700 px-2 py-0.5 text-[11px] hover:border-brand-500 hover:text-brand-400"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {scheduleType === 'once' ? (
              <div>
                <label htmlFor="sched-runat" className="block text-xs font-medium text-slate-500 mb-1">
                  Run at ({timezone})
                </label>
                <input
                  id="sched-runat"
                  type="datetime-local"
                  required
                  value={runAt}
                  onChange={(e) => setRunAt(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
                />
              </div>
            ) : null}

            <div>
              <label htmlFor="sched-prio" className="block text-xs font-medium text-slate-500 mb-1">
                Priority Level
              </label>
              <select
                id="sched-prio"
                value={priorityLevel}
                onChange={(e) => setPriorityLevel(e.target.value as PriorityLevel)}
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              >
                {PRIORITY_OPTIONS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="sched-misfire" className="block text-xs font-medium text-slate-500 mb-1">
                Misfire Policy
              </label>
              <select
                id="sched-misfire"
                value={misfirePolicy}
                onChange={(e) => setMisfirePolicy(e.target.value as MisfirePolicy)}
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              >
                <option value="skip">Skip missed runs</option>
                <option value="run_once">Run once catch-up</option>
                <option value="catch_up">Catch up (capped)</option>
              </select>
            </div>

            <div>
              <label htmlFor="sched-grace" className="block text-xs font-medium text-slate-500 mb-1">
                Grace window (s)
              </label>
              <input
                id="sched-grace"
                type="number"
                min={0}
                max={86400}
                value={graceSeconds}
                onChange={(e) => setGraceSeconds(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowForm(false)}
              className="rounded-lg border border-slate-200 dark:border-navy-700 px-3.5 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={createMutation.isPending}
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-500"
            >
              {createMutation.isPending ? 'Saving...' : 'Create Schedule'}
            </button>
          </div>
        </form>
      ) : null}

      {schedulesQuery.isError ? (
        <ErrorBanner
          message={(schedulesQuery.error as Error).message}
          onRetry={() => void schedulesQuery.refetch()}
        />
      ) : (
        <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 overflow-hidden">
          {schedulesQuery.isLoading ? (
            <TableSkeleton rows={5} />
          ) : !schedulesQuery.data?.items.length ? (
            <EmptyState
              icon={CalendarClock}
              title="No schedules configured"
              description="Add a recurring cron or one-time schedule to automate job execution."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 dark:bg-navy-900/70 text-xs uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <tr>
                    <th className="px-5 py-3">Job</th>
                    <th className="px-5 py-3">Type / Expression</th>
                    <th className="px-5 py-3">Status</th>
                    <th className="px-5 py-3">Priority</th>
                    <th className="px-5 py-3">Next Run (UTC)</th>
                    <th className="px-5 py-3">Last Run (UTC)</th>
                    <th className="px-5 py-3 text-right">Lifecycle</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-navy-700/60">
                  {schedulesQuery.data.items.map((s) => (
                    <tr key={s.id} className="hover:bg-slate-50 dark:hover:bg-navy-800/40">
                      <td className="px-5 py-3 font-medium">
                        {jobNameById.get(s.job_id) ?? shortId(s.job_id)}
                      </td>
                      <td className="px-5 py-3 text-xs">
                        <span className="uppercase font-semibold text-slate-600 dark:text-slate-300 mr-2">
                          {s.schedule_type}
                        </span>
                        {s.cron_expression ? (
                          <span className="font-mono text-brand-400">
                            {s.cron_expression} ({s.timezone})
                          </span>
                        ) : null}
                      </td>
                      <td className="px-5 py-3">
                        <StatusBadge status={s.status} />
                      </td>
                      <td className="px-5 py-3">
                        <PriorityBadge level={s.priority_level} />
                      </td>
                      <td className="px-5 py-3 font-mono text-xs whitespace-nowrap">
                        {formatUtcDate(s.next_run_at)}
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-500 dark:text-slate-400 whitespace-nowrap">
                        {formatUtcDate(s.last_run_at)}
                      </td>
                      <td className="px-5 py-3">
                        {user?.role !== 'viewer' ? (
                          <div className="flex justify-end gap-1.5">
                            {s.status === 'active' ? (
                              <button
                                type="button"
                                onClick={() => actionMutation.mutate({ id: s.id, action: 'pause' })}
                                title="Pause"
                                className="rounded-md border border-amber-500/30 p-1.5 text-amber-500 hover:bg-amber-500/15"
                              >
                                <Pause className="h-3.5 w-3.5" />
                              </button>
                            ) : s.status !== 'completed' ? (
                              <button
                                type="button"
                                onClick={() => actionMutation.mutate({ id: s.id, action: 'resume' })}
                                title="Resume"
                                className="rounded-md border border-emerald-500/30 p-1.5 text-emerald-500 hover:bg-emerald-500/15"
                              >
                                <Play className="h-3.5 w-3.5" />
                              </button>
                            ) : null}
                            {s.status !== 'disabled' && s.status !== 'completed' ? (
                              <button
                                type="button"
                                onClick={() => actionMutation.mutate({ id: s.id, action: 'disable' })}
                                title="Disable"
                                className="rounded-md border border-slate-400/30 p-1.5 text-slate-400 hover:bg-slate-500/15"
                              >
                                <PowerOff className="h-3.5 w-3.5" />
                              </button>
                            ) : s.status === 'disabled' ? (
                              <button
                                type="button"
                                onClick={() => actionMutation.mutate({ id: s.id, action: 'enable' })}
                                title="Enable"
                                className="rounded-md border border-emerald-500/30 p-1.5 text-emerald-500 hover:bg-emerald-500/15"
                              >
                                <Power className="h-3.5 w-3.5" />
                              </button>
                            ) : null}
                            <button
                              type="button"
                              onClick={() => {
                                if (window.confirm('Delete this schedule?')) {
                                  deleteMutation.mutate(s.id);
                                }
                              }}
                              title="Delete"
                              className="rounded-md border border-rose-500/30 p-1.5 text-rose-500 hover:bg-rose-500/15"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
