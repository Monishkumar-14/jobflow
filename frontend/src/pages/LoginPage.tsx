import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Activity, GitBranch, Lock, Server, ShieldCheck } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';

export function LoginPage() {
  const { login } = useAuth();
  const { notify } = useToast();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      notify('Welcome back to JobFlow.', 'success');
      navigate('/');
    } catch (err) {
      setError((err as Error).message || 'Sign in failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-2 bg-navy-950 text-slate-100">
      {/* Left hero panel */}
      <div className="hidden lg:flex flex-col justify-between border-r border-navy-700/70 bg-gradient-to-br from-navy-950 via-navy-900 to-[#0e2246] p-12">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-600 shadow-lg shadow-brand-600/30">
            <Activity className="h-5 w-5 text-white" />
          </div>
          <div>
            <p className="text-lg font-semibold tracking-tight text-white">JobFlow</p>
            <p className="text-xs uppercase tracking-wider text-brand-400">
              Distributed Job Scheduler
            </p>
          </div>
        </div>

        <div className="max-w-md space-y-6">
          <h1 className="text-3xl font-bold tracking-tight text-white leading-tight">
            Orchestrate distributed jobs & DAG workflows with confidence.
          </h1>
          <p className="text-sm text-slate-300 leading-relaxed">
            Schedule cron tasks, execute across scaled Celery workers, visualize DAG dependencies,
            and recover automatically from worker failures with full audit visibility.
          </p>
          <div className="grid grid-cols-1 gap-3 pt-2">
            {[
              { icon: GitBranch, text: 'DAG workflows with topological validation & parallel waves' },
              { icon: Server, text: 'Multi-worker execution with heartbeats & lease recovery' },
              { icon: ShieldCheck, text: 'Argon2id auth, rotating JWT tokens & strict RBAC' },
            ].map(({ icon: Icon, text }) => (
              <div
                key={text}
                className="flex items-center gap-3 rounded-lg border border-navy-700/80 bg-navy-850/70 px-4 py-3 text-sm text-slate-200"
              >
                <Icon className="h-4 w-4 text-brand-400 shrink-0" />
                <span>{text}</span>
              </div>
            ))}
          </div>
        </div>

        <p className="text-xs text-slate-500">JobFlow · Open-Source Distributed Orchestration</p>
      </div>

      {/* Right form panel */}
      <div className="flex items-center justify-center p-6 sm:p-10">
        <div className="w-full max-w-md space-y-6">
          <div className="lg:hidden flex items-center gap-2.5 justify-center mb-4">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-600">
              <Activity className="h-5 w-5 text-white" />
            </div>
            <span className="text-xl font-semibold text-white">JobFlow</span>
          </div>

          <div>
            <h2 className="text-2xl font-semibold text-white">Sign in</h2>
            <p className="mt-1 text-sm text-slate-400">
              Enter your credentials to access the control plane.
            </p>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {error ? (
              <div
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200"
              >
                {error}
              </div>
            ) : null}

            <div>
              <label htmlFor="login-email" className="block text-xs font-medium text-slate-300 mb-1.5">
                Email address
              </label>
              <input
                id="login-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="w-full rounded-lg border border-navy-700 bg-navy-900 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/25"
              />
            </div>

            <div>
              <label
                htmlFor="login-password"
                className="block text-xs font-medium text-slate-300 mb-1.5"
              >
                Password
              </label>
              <input
                id="login-password"
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full rounded-lg border border-navy-700 bg-navy-900 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/25"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-500 disabled:opacity-60 transition-colors"
            >
              <Lock className="h-4 w-4" />
              {submitting ? 'Signing in...' : 'Sign in'}
            </button>
          </form>

          <p className="text-center text-sm text-slate-400">
            Don&apos;t have an account?{' '}
            <Link to="/register" className="font-medium text-brand-400 hover:text-brand-300">
              Create one
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
