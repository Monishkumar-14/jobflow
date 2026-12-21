import React, { useCallback, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  addEdge,
  Background,
  Connection,
  Controls,
  Edge,
  Handle,
  MiniMap,
  Node,
  NodeProps,
  Position,
  ReactFlow,
  useEdgesState,
  useNodesState,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { GitBranch, Play, Plus, Save, Trash2 } from 'lucide-react';
import { api } from '../lib/api';
import { formatUtcDate, shortId } from '../lib/constants';
import { WorkflowNodeRunStatus } from '../types/api';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { ErrorBanner, PageHeader } from '../components/Feedback';
import { StatusBadge } from '../components/StatusBadge';

type DagNodeData = {
  label: string;
  node_key: string;
  job_id: string;
  status?: WorkflowNodeRunStatus;
};

const NODE_BORDER: Record<string, string> = {
  completed: 'border-emerald-500 shadow-emerald-500/20',
  running: 'border-blue-500 shadow-blue-500/30 ring-2 ring-blue-500/30',
  queued: 'border-sky-500 shadow-sky-500/20',
  pending: 'border-amber-500/70',
  failed: 'border-rose-500 shadow-rose-500/25',
  blocked: 'border-slate-500 opacity-75',
  skipped: 'border-slate-500 opacity-75',
  cancelled: 'border-slate-500 opacity-75',
};

function JobDagNode({ data }: NodeProps<Node<DagNodeData>>) {
  const statusClass =
    (data.status ? NODE_BORDER[data.status] : null) ??
    'border-slate-300 dark:border-navy-600 hover:border-brand-500';
  return (
    <div
      className={`min-w-[180px] rounded-xl border-2 bg-white dark:bg-navy-850 px-3.5 py-2.5 shadow-lg ${statusClass}`}
    >
      <Handle type="target" position={Position.Left} className="!bg-brand-500 !w-2.5 !h-2.5" />
      <p className="text-xs font-semibold text-slate-900 dark:text-white truncate">{data.label}</p>
      <p className="mt-0.5 text-[10px] font-mono text-slate-500 dark:text-slate-400 truncate">
        {data.node_key}
      </p>
      {data.status ? (
        <div className="mt-2">
          <StatusBadge status={data.status} />
        </div>
      ) : null}
      <Handle type="source" position={Position.Right} className="!bg-brand-500 !w-2.5 !h-2.5" />
    </div>
  );
}

const nodeTypes = { jobNode: JobDagNode };

export function WorkflowBuilderPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [mode, setMode] = useState<'view' | 'create'>('view');
  const [wfName, setWfName] = useState('');
  const [wfCron, setWfCron] = useState('');
  const [wfError, setWfError] = useState<string | null>(null);

  const [nodes, setNodes, onNodesChange] = useNodesState<Node<DagNodeData>>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);

  const jobsQuery = useQuery({
    queryKey: ['jobs', 'for-dag'],
    queryFn: () => api.jobs.list({ limit: 100 }),
  });

  const workflowsQuery = useQuery({
    queryKey: ['workflows'],
    queryFn: () => api.workflows.list({ limit: 50 }),
  });

  const detailQuery = useQuery({
    queryKey: ['workflow', selectedWorkflowId],
    queryFn: () => api.workflows.get(selectedWorkflowId!),
    enabled: Boolean(selectedWorkflowId) && mode === 'view',
  });

  const runsQuery = useQuery({
    queryKey: ['workflow-runs', selectedWorkflowId],
    queryFn: () => api.workflows.runs(selectedWorkflowId!),
    enabled: Boolean(selectedWorkflowId) && mode === 'view',
    refetchInterval: 5000,
  });

  const runDetailQuery = useQuery({
    queryKey: ['workflow-run-detail', selectedRunId],
    queryFn: () => api.workflows.getRun(selectedRunId!),
    enabled: Boolean(selectedRunId) && mode === 'view',
    refetchInterval: 4000,
  });

  // Choose graph overlay: live selected run > saved workflow definition
  const displayedGraph = useMemo(() => {
    if (mode === 'create') return { nodes, edges };
    const source = runDetailQuery.data?.graph ?? detailQuery.data?.graph;
    if (!source) return { nodes: [], edges: [] };
    return {
      nodes: source.nodes as Node<DagNodeData>[],
      edges: source.edges as Edge[],
    };
  }, [mode, nodes, edges, runDetailQuery.data, detailQuery.data]);

  const onConnect = useCallback(
    (connection: Connection) => {
      if (mode !== 'create') return;
      setEdges((eds) =>
        addEdge(
          {
            ...connection,
            id: `${connection.source}->${connection.target}`,
            animated: false,
          },
          eds,
        ),
      );
    },
    [mode, setEdges],
  );

  const addJobNodeToCanvas = (jobId: string, jobName: string) => {
    const idx = nodes.length + 1;
    const baseKey = jobName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_|_$/g, '')
      .slice(0, 32);
    const nodeKey = `${baseKey || 'step'}_${idx}`;
    const newNode: Node<DagNodeData> = {
      id: nodeKey,
      type: 'jobNode',
      position: { x: 80 + (idx % 4) * 240, y: 80 + Math.floor((idx - 1) / 4) * 140 },
      data: { label: jobName, node_key: nodeKey, job_id: jobId },
    };
    setNodes((prev) => [...prev, newNode]);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    if (mode !== 'create') return;
    const raw = e.dataTransfer.getData('application/jobflow-job');
    if (!raw) return;
    const job = JSON.parse(raw) as { id: string; name: string };
    addJobNodeToCanvas(job.id, job.name);
  };

  const saveMutation = useMutation({
    mutationFn: api.workflows.create,
    onSuccess: (created) => {
      notify(`Workflow '${created.name}' saved.`, 'success');
      setWfError(null);
      setMode('view');
      setSelectedWorkflowId(created.id);
      setSelectedRunId(null);
      void qc.invalidateQueries({ queryKey: ['workflows'] });
    },
    onError: (err: Error) => setWfError(err.message),
  });

  const runMutation = useMutation({
    mutationFn: (id: string) => api.workflows.run(id),
    onSuccess: (run) => {
      notify('Workflow run started.', 'success');
      setSelectedRunId(run.id);
      void qc.invalidateQueries({ queryKey: ['workflow-runs', selectedWorkflowId] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.workflows.delete(id),
    onSuccess: () => {
      notify('Workflow deleted.', 'info');
      setSelectedWorkflowId(null);
      setSelectedRunId(null);
      void qc.invalidateQueries({ queryKey: ['workflows'] });
    },
    onError: (err: Error) => notify(err.message, 'error'),
  });

  const handleSave = () => {
    setWfError(null);
    if (!wfName.trim()) {
      setWfError('Workflow name is required.');
      return;
    }
    if (nodes.length === 0) {
      setWfError('Drag or add at least one job node onto the canvas.');
      return;
    }
    saveMutation.mutate({
      name: wfName.trim(),
      cron_expression: wfCron.trim() || null,
      timezone: 'UTC',
      nodes: nodes.map((n) => ({
        node_key: n.data.node_key,
        job_id: n.data.job_id,
        label: n.data.label,
        position_x: Math.round(n.position.x),
        position_y: Math.round(n.position.y),
      })),
      dependencies: edges.map((e) => ({
        parent_node_key: e.source,
        child_node_key: e.target,
      })),
    });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Workflow Builder"
        description="Build, validate, trigger, and inspect Airflow-style DAG pipelines with React Flow."
        actions={
          user?.role !== 'viewer' ? (
            mode === 'view' ? (
              <>
                {selectedWorkflowId ? (
                  <>
                    <button
                      type="button"
                      onClick={() => runMutation.mutate(selectedWorkflowId)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-emerald-500"
                    >
                      <Play className="h-4 w-4" /> Trigger DAG
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (window.confirm('Delete this workflow?')) {
                          deleteMutation.mutate(selectedWorkflowId);
                        }
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-2 text-sm font-medium text-rose-500 hover:bg-rose-500/10"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </>
                ) : null}
                <button
                  type="button"
                  onClick={() => {
                    setMode('create');
                    setSelectedRunId(null);
                    setWfError(null);
                    setWfName('');
                    setWfCron('');
                    setNodes([]);
                    setEdges([]);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500"
                >
                  <Plus className="h-4 w-4" /> New DAG
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => setMode('view')}
                  className="rounded-lg border border-slate-200 dark:border-navy-700 px-3.5 py-2 text-sm"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleSave}
                  disabled={saveMutation.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-brand-500"
                >
                  <Save className="h-4 w-4" />
                  {saveMutation.isPending ? 'Validating...' : 'Save DAG'}
                </button>
              </>
            )
          ) : null
        }
      />

      {wfError ? <ErrorBanner message={wfError} /> : null}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left Palette / Workflow List */}
        <div className="lg:col-span-3 space-y-4">
          {mode === 'create' ? (
            <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4 space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                DAG Settings
              </h2>
              <input
                value={wfName}
                onChange={(e) => setWfName(e.target.value)}
                placeholder="Workflow name (e.g. nightly-etl)"
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-sm"
              />
              <input
                value={wfCron}
                onChange={(e) => setWfCron(e.target.value)}
                placeholder="Optional cron (e.g. 0 2 * * *)"
                className="w-full rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 font-mono text-xs"
              />
              <h3 className="pt-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
                Job Palette (drag or click)
              </h3>
              <div className="space-y-1.5 max-h-80 overflow-y-auto">
                {(jobsQuery.data?.items ?? []).map((job) => (
                  <button
                    key={job.id}
                    type="button"
                    draggable
                    onDragStart={(e) =>
                      e.dataTransfer.setData(
                        'application/jobflow-job',
                        JSON.stringify({ id: job.id, name: job.name }),
                      )
                    }
                    onClick={() => addJobNodeToCanvas(job.id, job.name)}
                    className="flex w-full items-center justify-between rounded-lg border border-slate-200 dark:border-navy-700 bg-slate-50 dark:bg-navy-900 px-3 py-2 text-left text-xs hover:border-brand-500"
                  >
                    <span className="font-medium truncate">{job.name}</span>
                    <Plus className="h-3.5 w-3.5 text-brand-400 shrink-0" />
                  </button>
                ))}
              </div>
              <p className="text-[11px] text-slate-500">
                Connect right handle → left handle to add parent → child dependencies. Backend validates cycles.
              </p>
            </div>
          ) : (
            <>
              <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4 space-y-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                  Saved Workflows
                </h2>
                {!workflowsQuery.data?.items.length ? (
                  <p className="text-xs text-slate-500">
                    No DAG workflows yet. Click &ldquo;New DAG&rdquo; to build one.
                  </p>
                ) : (
                  workflowsQuery.data.items.map((wf) => (
                    <button
                      key={wf.id}
                      type="button"
                      onClick={() => {
                        setSelectedWorkflowId(wf.id);
                        setSelectedRunId(null);
                      }}
                      className={`flex w-full flex-col rounded-lg border px-3 py-2.5 text-left transition-colors ${
                        selectedWorkflowId === wf.id
                          ? 'border-brand-500 bg-brand-600/10'
                          : 'border-slate-200 dark:border-navy-700 hover:border-brand-500/60'
                      }`}
                    >
                      <span className="text-sm font-medium truncate">{wf.name}</span>
                      <span className="text-[11px] font-mono text-slate-500">
                        {wf.cron_expression ?? 'Manual trigger'}
                      </span>
                    </button>
                  ))
                )}
              </div>

              {selectedWorkflowId && runsQuery.data?.items.length ? (
                <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4 space-y-2">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Recent DAG Runs
                  </h2>
                  {runsQuery.data.items.slice(0, 6).map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => setSelectedRunId(r.id)}
                      className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-xs ${
                        selectedRunId === r.id
                          ? 'border-brand-500 bg-brand-600/10'
                          : 'border-slate-200 dark:border-navy-700 hover:border-brand-500/60'
                      }`}
                    >
                      <div className="text-left">
                        <span className="font-mono block">{shortId(r.id)}</span>
                        <span className="text-[10px] text-slate-500">
                          {formatUtcDate(r.created_at).slice(0, 16)}
                        </span>
                      </div>
                      <StatusBadge status={r.status} />
                    </button>
                  ))}
                </div>
              ) : null}
            </>
          )}
        </div>

        {/* Right React Flow Canvas */}
        <div className="lg:col-span-9 space-y-3">
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleDrop}
            className="h-[560px] rounded-xl border border-slate-200 dark:border-navy-700/80 bg-white dark:bg-[#050a14] overflow-hidden relative"
          >
            {mode === 'view' && !selectedWorkflowId ? (
              <div className="flex h-full flex-col items-center justify-center text-center p-6">
                <GitBranch className="h-10 w-10 text-slate-400 mb-3" />
                <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
                  Select a workflow or build a new DAG
                </p>
                <p className="mt-1 text-xs text-slate-500 max-w-sm">
                  Visualize topological execution waves, live node status colors, and parent→child dependencies.
                </p>
              </div>
            ) : (
              <ReactFlow
                nodes={displayedGraph.nodes}
                edges={displayedGraph.edges}
                nodeTypes={nodeTypes}
                onNodesChange={mode === 'create' ? onNodesChange : undefined}
                onEdgesChange={mode === 'create' ? onEdgesChange : undefined}
                onConnect={onConnect}
                fitView
              >
                <Background gap={20} size={1} color="#1e325c" />
                <Controls />
                <MiniMap
                  nodeColor="#3b82f6"
                  maskColor="rgba(7,13,26,0.75)"
                  className="!bg-navy-900 !border !border-navy-700"
                />
              </ReactFlow>
            )}
          </div>

          {mode === 'view' && detailQuery.data?.execution_levels.length ? (
            <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-4">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                Topological Execution Waves (Parallelizable Stages)
              </p>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                {detailQuery.data.execution_levels.map((level, idx) => (
                  <div key={idx} className="flex items-center gap-2">
                    <span className="rounded-md border border-brand-500/30 bg-brand-500/10 px-2.5 py-1 font-mono text-brand-400">
                      Wave {idx + 1}: {level.join(', ')}
                    </span>
                    {idx < detailQuery.data!.execution_levels.length - 1 ? (
                      <span className="text-slate-500">→</span>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
