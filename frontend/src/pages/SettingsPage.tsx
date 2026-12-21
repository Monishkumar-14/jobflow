import { useQuery } from '@tanstack/react-query';
import { LogOut, Moon, RefreshCw, Shield, Sun } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import { formatUtcDate } from '../lib/constants';
import { useAuth } from '../contexts/AuthContext';
import { useTheme } from '../contexts/ThemeContext';
import { useToast } from '../contexts/ToastContext';
import { PageHeader } from '../components/Feedback';
import { StatusBadge } from '../components/StatusBadge';

export function SettingsPage() {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { notify } = useToast();
  const navigate = useNavigate();

  const healthQuery = useQuery({
    queryKey: ['system-health'],
    queryFn: api.health,
    refetchInterval: 15000,
  });

  const handleLogoutAll = async () => {
    await logout(true);
    notify('Revoked all active sessions and signed out.', 'info');
    navigate('/login');
  };

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader
        title="Settings"
        description="Account profile, theme preferences, live backend health, and session security."
      />

      {/* Profile */}
      <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-6 space-y-4">
        <div className="flex items-center gap-2.5">
          <Shield className="h-5 w-5 text-brand-400" />
          <h2 className="text-sm font-semibold">Account Profile</h2>
        </div>
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
          <div>
            <dt className="text-xs text-slate-500">Full Name</dt>
            <dd className="mt-0.5 font-medium">{user?.full_name}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Email</dt>
            <dd className="mt-0.5 font-mono text-xs">{user?.email}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Role</dt>
            <dd className="mt-0.5 capitalize font-semibold text-brand-400">{user?.role}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Last Login (UTC)</dt>
            <dd className="mt-0.5 font-mono text-xs">{formatUtcDate(user?.last_login_at)}</dd>
          </div>
        </dl>
      </div>

      {/* Live Backend Health */}
      <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold">Backend &amp; Database Health</h2>
          <button
            type="button"
            onClick={() => void healthQuery.refetch()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-navy-700 px-2.5 py-1 text-xs"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${healthQuery.isFetching ? 'animate-spin' : ''}`} />
            Check
          </button>
        </div>
        {healthQuery.data ? (
          <dl className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-sm">
            <div>
              <dt className="text-xs text-slate-500">API Status</dt>
              <dd className="mt-1">
                <StatusBadge status={healthQuery.data.status} />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Database</dt>
              <dd className="mt-1">
                <StatusBadge status={healthQuery.data.database.status} />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">DB Latency</dt>
              <dd className="mt-1 font-mono text-xs">
                {healthQuery.data.database.latency_ms ?? '—'} ms
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Version</dt>
              <dd className="mt-1 font-mono text-xs">{healthQuery.data.version}</dd>
            </div>
          </dl>
        ) : (
          <p className="text-xs text-slate-500">Checking API health...</p>
        )}
      </div>

      {/* Theme & Security */}
      <div className="rounded-xl border border-slate-200 dark:border-navy-700/70 bg-white dark:bg-navy-850 p-6 space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold">Appearance</h2>
            <p className="text-xs text-slate-500">Switch between dark navy and clean light theme.</p>
          </div>
          <button
            type="button"
            onClick={toggleTheme}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 dark:border-navy-700 px-3.5 py-2 text-sm font-medium hover:bg-slate-100 dark:hover:bg-navy-800"
          >
            {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            {theme === 'dark' ? 'Switch to Light' : 'Switch to Dark'}
          </button>
        </div>

        <div className="border-t border-slate-200 dark:border-navy-700/70 pt-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-rose-400">Session Security</h2>
            <p className="text-xs text-slate-500">
              Revoke every active refresh token issued to your account.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void handleLogoutAll()}
            className="inline-flex items-center gap-2 rounded-lg border border-rose-500/40 px-3.5 py-2 text-sm font-medium text-rose-500 hover:bg-rose-500/10"
          >
            <LogOut className="h-4 w-4" />
            Sign out all sessions
          </button>
        </div>
      </div>
    </div>
  );
}
