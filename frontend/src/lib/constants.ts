import { PriorityLevel } from '../types/api';

export const JOB_TYPE_OPTIONS = [
  { value: 'sample_report', label: 'Sample Report' },
  { value: 'sample_csv', label: 'Sample CSV Processor' },
  { value: 'calculate_stats', label: 'Calculate Statistics' },
  { value: 'data_backup', label: 'Simulate Data Backup' },
  { value: 'long_running_computation', label: 'Long-Running Computation' },
  { value: 'report_generation', label: 'Report Generation' },
  { value: 'data_sync', label: 'Data Sync' },
  { value: 'email_notification', label: 'Email Notification' },
  { value: 'cache_cleanup', label: 'Cache Cleanup' },
  { value: 'http_request', label: 'HTTP Request' },
  { value: 'health_ping', label: 'Health Ping' },
  { value: 'noop', label: 'No-Op Diagnostic' },
] as const;

export const DEFAULT_PAYLOAD_TEMPLATES: Record<string, Record<string, unknown>> = {
  sample_report: { report_name: 'daily-operations-summary', rows: 50, format: 'summary' },
  sample_csv: { sample_rows: 25 },
  calculate_stats: { values: [12.5, 18.0, 24.5, 31.0, 42.0] },
  data_backup: {
    source_dataset: 'jobflow_analytics',
    destination_bucket: 'simulated-archive-01',
    record_count: 1000,
    chunks: 4,
  },
  long_running_computation: { iterations: 10000, steps: 5, step_delay_seconds: 0.2 },
  report_generation: { report_id: 'sales_daily', format: 'csv' },
  data_sync: { source: 'crm', target: 'warehouse' },
  email_notification: { template: 'daily_digest' },
  cache_cleanup: { namespace: 'sessions' },
  http_request: { endpoint: 'health' },
  health_ping: {},
  noop: {},
};

export const PRIORITY_OPTIONS: Array<{ value: PriorityLevel; label: string; numeric: number }> = [
  { value: 'critical', label: 'Critical (10)', numeric: 10 },
  { value: 'high', label: 'High (8)', numeric: 8 },
  { value: 'medium', label: 'Medium (5)', numeric: 5 },
  { value: 'low', label: 'Low (2)', numeric: 2 },
];

export const COMMON_TIMEZONES = [
  'UTC',
  'Asia/Kolkata',
  'America/New_York',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
];

export const CRON_PRESETS = [
  { label: 'Every 5 min', expr: '*/5 * * * *' },
  { label: 'Hourly', expr: '0 * * * *' },
  { label: 'Daily 09:00', expr: '0 9 * * *' },
  { label: 'Weekdays 09:00', expr: '0 9 * * 1-5' },
  { label: 'Midnight UTC', expr: '0 0 * * *' },
];

export function formatUtcDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function shortId(id: string | null | undefined): string {
  if (!id) return '—';
  return id.slice(0, 8);
}

export function priorityLabel(value: number): PriorityLevel {
  if (value >= 9) return 'critical';
  if (value >= 7) return 'high';
  if (value >= 4) return 'medium';
  return 'low';
}
