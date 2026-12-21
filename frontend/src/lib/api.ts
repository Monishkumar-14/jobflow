import {
  DeadLetterJob,
  ExecutionLog,
  HealthResponse,
  Job,
  JobCreateInput,
  JobRun,
  JobUpdateInput,
  MetricsSummary,
  PaginatedResponse,
  RecoveryEvent,
  Schedule,
  ScheduleCreateInput,
  TokenResponse,
  User,
  WorkflowCreateInput,
  WorkflowDetail,
  WorkflowRunDetail,
  WorkflowRunSummary,
  WorkflowSummary,
  Worker,
} from '../types/api';

import {
  DEMO_DEAD_LETTERS,
  DEMO_HEALTH,
  DEMO_JOB_RUNS,
  DEMO_JOBS,
  DEMO_LOGS,
  DEMO_METRICS_SUMMARY,
  DEMO_RECOVERY_EVENTS,
  DEMO_SCHEDULES,
  DEMO_USER,
  DEMO_WORKERS,
  DEMO_WORKFLOW_DETAIL,
  DEMO_WORKFLOW_RUN_DETAIL,
  DEMO_WORKFLOW_RUN_SUMMARY,
  DEMO_WORKFLOW_SUMMARY,
  IS_DEMO_MODE,
  demoPage,
} from './demoData';

const ACCESS_TOKEN_KEY = 'jobflow_access_token';
const REFRESH_TOKEN_KEY = 'jobflow_refresh_token';

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const tokenStore = {
  getAccess: () => localStorage.getItem(ACCESS_TOKEN_KEY),
  getRefresh: () => localStorage.getItem(REFRESH_TOKEN_KEY),
  set: (access: string, refresh: string) => {
    localStorage.setItem(ACCESS_TOKEN_KEY, access);
    localStorage.setItem(REFRESH_TOKEN_KEY, refresh);
  },
  clear: () => {
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
  },
};

let onAuthExpired: (() => void) | null = null;
export function setAuthExpiredHandler(handler: () => void) {
  onAuthExpired = handler;
}

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? '';
let refreshPromise: Promise<boolean> | null = null;

async function tryRefreshTokens(): Promise<boolean> {
  const refresh = tokenStore.getRefresh();
  if (!refresh) return false;
  if (refreshPromise) return refreshPromise;

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (!res.ok) {
        tokenStore.clear();
        return false;
      }
      const data = (await res.json()) as TokenResponse;
      tokenStore.set(data.access_token, data.refresh_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  retryOn401 = true,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const token = tokenStore.getAccess();
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });

  if (res.status === 401 && retryOn401 && !path.includes('/auth/login') && !path.includes('/auth/refresh')) {
    const refreshed = await tryRefreshTokens();
    if (refreshed) {
      return request<T>(path, options, false);
    }
    tokenStore.clear();
    onAuthExpired?.();
  }

  if (res.status === 204) {
    return undefined as T;
  }

  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }

  if (!res.ok) {
    const errObj = (body as { error?: { code?: string; message?: string; details?: unknown } } | null)?.error;
    throw new ApiError(
      res.status,
      errObj?.code ?? 'HTTP_ERROR',
      errObj?.message ?? `Request failed (${res.status})`,
      errObj?.details,
    );
  }

  return body as T;
}

function toQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      qs.set(k, String(v));
    }
  });
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : '';
}

function readOnlyDemoError(): never {
  throw new ApiError(
    403,
    'DEMO_READ_ONLY',
    'Public demo mode is read-only (simulated data). Run Docker Compose locally for live execution.',
  );
}

export const api = {
  health: () =>
    IS_DEMO_MODE ? Promise.resolve(DEMO_HEALTH) : request<HealthResponse>('/health', {}, false),

  auth: {
    register: (data: {
      email: string;
      full_name: string;
      password: string;
      role: 'developer' | 'viewer';
    }) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<User>('/api/v1/auth/register', { method: 'POST', body: JSON.stringify(data) }, false),
    login: (data: { email: string; password: string }) =>
      IS_DEMO_MODE
        ? Promise.resolve<TokenResponse>({
            access_token: 'demo',
            refresh_token: 'demo',
            token_type: 'bearer',
            expires_in: 3600,
          })
        : request<TokenResponse>('/api/v1/auth/login', { method: 'POST', body: JSON.stringify(data) }, false),
    me: () => (IS_DEMO_MODE ? Promise.resolve(DEMO_USER) : request<User>('/api/v1/auth/me')),
    logout: (refreshToken?: string | null) =>
      IS_DEMO_MODE
        ? Promise.resolve({ message: 'Demo mode session reset.' })
        : request<{ message: string }>('/api/v1/auth/logout', {
            method: 'POST',
            body: JSON.stringify(refreshToken ? { refresh_token: refreshToken } : {}),
          }),
  },

  jobs: {
    list: (params: {
      limit?: number;
      offset?: number;
      status?: string;
      job_type?: string;
      is_enabled?: boolean;
      search?: string;
    } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_JOBS))
        : request<PaginatedResponse<Job>>(`/api/v1/jobs${toQuery(params)}`),
    get: (id: string) =>
      IS_DEMO_MODE
        ? Promise.resolve(DEMO_JOBS.find((j) => j.id === id) ?? DEMO_JOBS[0])
        : request<Job>(`/api/v1/jobs/${id}`),
    create: (data: JobCreateInput) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<Job>('/api/v1/jobs', { method: 'POST', body: JSON.stringify(data) }),
    update: (id: string, data: JobUpdateInput) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<Job>(`/api/v1/jobs/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
    delete: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<void>(`/api/v1/jobs/${id}`, { method: 'DELETE' }),
    trigger: (id: string, priority_level?: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<JobRun>(`/api/v1/jobs/${id}/trigger`, {
            method: 'POST',
            body: JSON.stringify(priority_level ? { priority_level } : {}),
          }),
  },

  schedules: {
    list: (params: { limit?: number; offset?: number; job_id?: string; status?: string } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_SCHEDULES))
        : request<PaginatedResponse<Schedule>>(`/api/v1/schedules${toQuery(params)}`),
    create: (data: ScheduleCreateInput) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<Schedule>('/api/v1/schedules', { method: 'POST', body: JSON.stringify(data) }),
    delete: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<void>(`/api/v1/schedules/${id}`, { method: 'DELETE' }),
    action: (id: string, action: 'enable' | 'disable' | 'pause' | 'resume') =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<Schedule>(`/api/v1/schedules/${id}/${action}`, { method: 'POST' }),
  },

  jobRuns: {
    list: (params: { limit?: number; offset?: number; job_id?: string; status?: string } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_JOB_RUNS))
        : request<PaginatedResponse<JobRun>>(`/api/v1/job-runs${toQuery(params)}`),
    get: (id: string) =>
      IS_DEMO_MODE
        ? Promise.resolve(DEMO_JOB_RUNS.find((r) => r.id === id) ?? DEMO_JOB_RUNS[0])
        : request<JobRun>(`/api/v1/job-runs/${id}`),
    logs: (id: string, limit = 200) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_LOGS))
        : request<PaginatedResponse<ExecutionLog>>(`/api/v1/job-runs/${id}/logs?limit=${limit}`),
    cancel: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<JobRun>(`/api/v1/job-runs/${id}/cancel`, { method: 'POST' }),
    retry: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<JobRun>(`/api/v1/job-runs/${id}/retry`, { method: 'POST' }),
  },

  workers: {
    list: (params: { limit?: number; status?: string } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_WORKERS))
        : request<PaginatedResponse<Worker>>(`/api/v1/workers${toQuery(params)}`),
    get: (id: string) =>
      IS_DEMO_MODE
        ? Promise.resolve(DEMO_WORKERS.find((w) => w.id === id) ?? DEMO_WORKERS[0])
        : request<Worker>(`/api/v1/workers/${id}`),
  },

  workflows: {
    list: (params: { limit?: number; offset?: number } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage([DEMO_WORKFLOW_SUMMARY]))
        : request<PaginatedResponse<WorkflowSummary>>(`/api/v1/workflows${toQuery(params)}`),
    get: (id: string) =>
      IS_DEMO_MODE
        ? Promise.resolve(DEMO_WORKFLOW_DETAIL)
        : request<WorkflowDetail>(`/api/v1/workflows/${id}`),
    create: (data: WorkflowCreateInput) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<WorkflowDetail>('/api/v1/workflows', { method: 'POST', body: JSON.stringify(data) }),
    delete: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<void>(`/api/v1/workflows/${id}`, { method: 'DELETE' }),
    run: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<WorkflowRunDetail>(`/api/v1/workflows/${id}/run`, { method: 'POST', body: '{}' }),
    runs: (id: string) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage([DEMO_WORKFLOW_RUN_SUMMARY]))
        : request<PaginatedResponse<WorkflowRunSummary>>(`/api/v1/workflows/${id}/runs?limit=20`),
    getRun: (runId: string) =>
      IS_DEMO_MODE
        ? Promise.resolve(DEMO_WORKFLOW_RUN_DETAIL)
        : request<WorkflowRunDetail>(`/api/v1/workflow-runs/${runId}`),
  },

  recovery: {
    deadLetters: (params: { limit?: number; offset?: number; status?: string } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_DEAD_LETTERS))
        : request<PaginatedResponse<DeadLetterJob>>(`/api/v1/dead-letter-jobs${toQuery(params)}`),
    retryDeadLetter: (id: string) =>
      IS_DEMO_MODE
        ? Promise.reject(readOnlyDemoError())
        : request<JobRun>(`/api/v1/dead-letter-jobs/${id}/retry`, { method: 'POST' }),
    events: (params: { limit?: number; event_type?: string } = {}) =>
      IS_DEMO_MODE
        ? Promise.resolve(demoPage(DEMO_RECOVERY_EVENTS))
        : request<PaginatedResponse<RecoveryEvent>>(`/api/v1/recovery-events${toQuery(params)}`),
  },

  metrics: {
    summary: () =>
      IS_DEMO_MODE
        ? Promise.resolve(DEMO_METRICS_SUMMARY)
        : request<MetricsSummary>('/api/v1/metrics/summary'),
  },
};
