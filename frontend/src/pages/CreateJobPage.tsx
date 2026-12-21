import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Save } from 'lucide-react';
import { api } from '../lib/api';
import {
  DEFAULT_PAYLOAD_TEMPLATES,
  JOB_TYPE_OPTIONS,
  PRIORITY_OPTIONS,
} from '../lib/constants';
import { JobType } from '../types/api';
import { useToast } from '../contexts/ToastContext';
import { ErrorBanner, PageHeader } from '../components/Feedback';

export function CreateJobPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { notify } = useToast();

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [jobType, setJobType] = useState<JobType>('sample_report');
  const [payloadText, setPayloadText] = useState(
    JSON.stringify(DEFAULT_PAYLOAD_TEMPLATES.sample_report, null, 2),
  );
  const [priority, setPriority] = useState(5);
  const [maxRetries, setMaxRetries] = useState(3);
  const [retryDelay, setRetryDelay] = useState(5);
  const [timeoutSeconds, setTimeoutSeconds] = useState(300);
  const [idempotencyKey, setIdempotencyKey] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const createMutation = useMutation({
    mutationFn: api.jobs.create,
    onSuccess: (job) => {
      void qc.invalidateQueries({ queryKey: ['jobs'] });
      notify(`Created job '${job.name}'.`, 'success');
      navigate(`/jobs/${job.id}`);
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const handleJobTypeChange = (nextType: JobType) => {
    setJobType(nextType);
    const tpl = DEFAULT_PAYLOAD_TEMPLATES[nextType] ?? {};
    setPayloadText(JSON.stringify(tpl, null, 2));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    let parsedPayload: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(payloadText || '{}');
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        setFormError('Payload must be a valid JSON object.');
        return;
      }
      parsedPayload = parsed as Record<string, unknown>;
    } catch {
      setFormError('Payload contains invalid JSON syntax.');
      return;
    }

    createMutation.mutate({
      name: name.trim(),
      description: description.trim() || null,
      job_type: jobType,
      payload: parsedPayload,
      priority,
      max_retries: maxRetries,
      retry_delay_seconds: retryDelay,
      timeout_seconds: timeoutSeconds,
      idempotency_key: idempotencyKey.trim() || null,
    });
  };

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Create Job"
        description="Define a safe, allowlisted job template with priority, timeout, and retry settings."
      />

      <form
        onSubmit={handleSubmit}
        className="space-y-6 rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-6"
      >
        {formError ? <ErrorBanner message={formError} /> : null}

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="sm:col-span-2">
            <label htmlFor="job-name" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Job name *
            </label>
            <input
              id="job-name"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="daily-revenue-report"
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="job-desc" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Description
            </label>
            <textarea
              id="job-desc"
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Generates the daily revenue summary report."
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="job-type" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Allowlisted Job Type *
            </label>
            <select
              id="job-type"
              value={jobType}
              onChange={(e) => handleJobTypeChange(e.target.value as JobType)}
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            >
              {JOB_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label} ({opt.value})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="job-priority" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Priority
            </label>
            <select
              id="job-priority"
              value={priority}
              onChange={(e) => setPriority(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            >
              {PRIORITY_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.numeric}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="job-retries" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Max retries
            </label>
            <input
              id="job-retries"
              type="number"
              min={0}
              max={20}
              value={maxRetries}
              onChange={(e) => setMaxRetries(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="job-retry-delay" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Base retry delay (seconds)
            </label>
            <input
              id="job-retry-delay"
              type="number"
              min={0}
              max={86400}
              value={retryDelay}
              onChange={(e) => setRetryDelay(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="job-timeout" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Execution timeout (seconds)
            </label>
            <input
              id="job-timeout"
              type="number"
              min={1}
              max={86400}
              value={timeoutSeconds}
              onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="job-idem" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Idempotency key (optional)
            </label>
            <input
              id="job-idem"
              value={idempotencyKey}
              onChange={(e) => setIdempotencyKey(e.target.value)}
              placeholder="job-sales-v1"
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="job-payload" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1.5">
              Job Parameters (JSON)
            </label>
            <textarea
              id="job-payload"
              rows={7}
              value={payloadText}
              onChange={(e) => setPayloadText(e.target.value)}
              className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-[#050a14] px-3.5 py-2.5 font-mono text-xs focus:border-brand-500 focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Arbitrary shell command keys (`command`, `shell`, `script`, `exec`, `eval`) are rejected by the backend.
            </p>
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 pt-2 border-t border-slate-200 dark:border-navy-700/70">
          <button
            type="button"
            onClick={() => navigate('/jobs')}
            className="rounded-lg border border-slate-200 dark:border-navy-700 px-4 py-2 text-sm font-medium hover:bg-slate-100 dark:hover:bg-navy-800"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={createMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-500 disabled:opacity-60"
          >
            <Save className="h-4 w-4" />
            {createMutation.isPending ? 'Creating...' : 'Create Job'}
          </button>
        </div>
      </form>
    </div>
  );
}
