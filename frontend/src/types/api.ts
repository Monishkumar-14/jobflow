export type UserRole = 'admin' | 'developer' | 'viewer';

export type JobType =
  | 'sample_report'
  | 'sample_csv'
  | 'calculate_stats'
  | 'data_backup'
  | 'long_running_computation'
  | 'report_generation'
  | 'data_sync'
  | 'email_notification'
  | 'cache_cleanup'
  | 'http_request'
  | 'health_ping'
  | 'noop';

export type JobStatus = 'active' | 'paused' | 'archived';
export type ScheduleType = 'immediate' | 'once' | 'cron';
export type ScheduleStatus = 'active' | 'paused' | 'disabled' | 'completed' | 'error';
export type PriorityLevel = 'critical' | 'high' | 'medium' | 'low';
export type MisfirePolicy = 'skip' | 'run_once' | 'catch_up';
export type RunStatus =
  | 'pending'
  | 'queued'
  | 'running'
  | 'completed'
  | 'succeeded'
  | 'failed'
  | 'retrying'
  | 'cancelled'
  | 'timed_out';
export type WorkerStatus = 'online' | 'idle' | 'busy' | 'offline' | 'draining';
export type LogLevel = 'debug' | 'info' | 'warning' | 'error' | 'critical';
export type DeadLetterStatus = 'unresolved' | 'requeued' | 'dismissed';
export type WorkflowRunStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
export type WorkflowNodeRunStatus =
  | 'pending'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'blocked'
  | 'skipped'
  | 'cancelled';

export interface PaginationMeta {
  total: number;
  limit: number;
  offset: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  pagination: PaginationMeta;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface HealthResponse {
  status: 'healthy' | 'degraded';
  service: string;
  version: string;
  environment: string;
  timestamp: string;
  database: {
    status: 'connected' | 'disconnected';
    latency_ms: number | null;
    error: string | null;
  };
}

export interface Job {
  id: string;
  owner_id: string | null;
  name: string;
  description: string | null;
  job_type: JobType;
  payload: Record<string, unknown>;
  status: JobStatus;
  priority: number;
  max_retries: number;
  retry_delay_seconds: number;
  timeout_seconds: number;
  is_enabled: boolean;
  idempotency_key: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobCreateInput {
  name: string;
  description?: string | null;
  job_type: JobType;
  payload: Record<string, unknown>;
  status?: JobStatus;
  priority: number;
  max_retries: number;
  retry_delay_seconds: number;
  timeout_seconds: number;
  is_enabled?: boolean;
  idempotency_key?: string | null;
}

export interface JobUpdateInput {
  name?: string;
  description?: string | null;
  job_type?: JobType;
  payload?: Record<string, unknown>;
  status?: JobStatus;
  priority?: number;
  max_retries?: number;
  retry_delay_seconds?: number;
  timeout_seconds?: number;
  is_enabled?: boolean;
}

export interface Schedule {
  id: string;
  job_id: string;
  schedule_type: ScheduleType;
  status: ScheduleStatus;
  priority: number;
  priority_level: PriorityLevel;
  cron_expression: string | null;
  run_at: string | null;
  timezone: string;
  misfire_policy: MisfirePolicy;
  misfire_grace_seconds: number;
  is_active: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleCreateInput {
  job_id: string;
  schedule_type: ScheduleType;
  cron_expression?: string | null;
  run_at?: string | null;
  timezone: string;
  priority_level: PriorityLevel;
  misfire_policy: MisfirePolicy;
  misfire_grace_seconds: number;
}

export interface JobRun {
  id: string;
  job_id: string;
  schedule_id: string | null;
  worker_id: string | null;
  status: RunStatus;
  attempt: number;
  priority: number;
  priority_level: PriorityLevel;
  occurrence_id: string | null;
  idempotency_key: string | null;
  celery_task_id: string | null;
  scheduled_for: string | null;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  duration_ms: number | null;
  lease_owner_worker_id: string | null;
  lease_expires_at: string | null;
  next_retry_at: string | null;
  failure_kind: string | null;
  last_error_at: string | null;
  result: Record<string, unknown> | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ExecutionLog {
  id: string;
  job_run_id: string;
  level: LogLevel;
  message: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface Worker {
  id: string;
  name: string;
  hostname: string;
  status: WorkerStatus;
  concurrency: number;
  active_tasks: number;
  capabilities: string[];
  queues: string[];
  version: string;
  last_heartbeat_at: string | null;
  seconds_since_heartbeat: number | null;
  registered_at: string;
  updated_at: string;
}

export interface ReactFlowGraph {
  nodes: Array<{
    id: string;
    type: string;
    position: { x: number; y: number };
    data: {
      label: string;
      node_key: string;
      job_id: string;
      status?: WorkflowNodeRunStatus;
    };
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    animated: boolean;
  }>;
}

export interface WorkflowSummary {
  id: string;
  owner_id: string | null;
  name: string;
  description: string | null;
  is_active: boolean;
  priority: number;
  cron_expression: string | null;
  timezone: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowDetail extends WorkflowSummary {
  topological_order: string[];
  execution_levels: string[][];
  graph: ReactFlowGraph;
}

export interface WorkflowCreateInput {
  name: string;
  description?: string | null;
  is_active?: boolean;
  priority?: number;
  cron_expression?: string | null;
  timezone?: string;
  nodes: Array<{
    node_key: string;
    job_id: string;
    label?: string;
    position_x?: number;
    position_y?: number;
  }>;
  dependencies: Array<{
    parent_node_key: string;
    child_node_key: string;
  }>;
}

export interface WorkflowNodeRun {
  id: string;
  workflow_node_id: string;
  node_key: string;
  job_id: string;
  job_run_id: string | null;
  status: WorkflowNodeRunStatus;
  dispatch_key: string | null;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
}

export interface WorkflowRunSummary {
  id: string;
  workflow_id: string;
  trigger_type: string;
  status: WorkflowRunStatus;
  occurrence_id: string | null;
  idempotency_key: string | null;
  scheduled_for: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface WorkflowRunDetail extends WorkflowRunSummary {
  node_runs: WorkflowNodeRun[];
  graph: ReactFlowGraph;
}

export interface DeadLetterJob {
  id: string;
  job_run_id: string;
  job_id: string;
  failure_kind: string;
  attempts: number;
  error_message: string | null;
  last_worker_id: string | null;
  payload_snapshot: Record<string, unknown>;
  status: DeadLetterStatus;
  resolved_at: string | null;
  resolved_by_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface RecoveryEvent {
  id: string;
  event_type: string;
  job_run_id: string | null;
  worker_id: string | null;
  attempt: number | null;
  reason: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface MetricsSummary {
  timestamp: string;
  total_jobs: number;
  total_runs: number;
  status_counts: Record<string, number>;
  running_runs: number;
  completed_runs: number;
  failed_runs: number;
  retrying_runs: number;
  pending_runs: number;
  queued_runs: number;
  cancelled_runs: number;
  success_rate_pct: number;
  failure_rate_pct: number;
  avg_duration_ms: number;
  throughput: {
    completed_last_1h: number;
    completed_last_24h: number;
    runs_per_minute_1h: number;
  };
  queue_backlog: {
    total: number;
    outbox_pending: number;
    by_priority: Record<string, number>;
  };
  workers: {
    total: number;
    online: number;
    idle: number;
    busy: number;
    offline: number;
    draining: number;
  };
  recovery: {
    dead_letter_unresolved: number;
    total_events: number;
    by_type: Record<string, number>;
  };
}
