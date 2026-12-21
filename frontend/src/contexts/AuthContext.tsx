import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, setAuthExpiredHandler, tokenStore } from '../lib/api';
import { DEMO_USER, IS_DEMO_MODE } from '../lib/demoData';
import { User } from '../types/api';

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (data: {
    email: string;
    full_name: string;
    password: string;
    role: 'developer' | 'viewer';
  }) => Promise<void>;
  logout: (allSessions?: boolean) => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshProfile = useCallback(async () => {
    if (IS_DEMO_MODE) {
      setUser(DEMO_USER);
      setLoading(false);
      return;
    }
    if (!tokenStore.getAccess()) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const profile = await api.auth.me();
      setUser(profile);
    } catch {
      tokenStore.clear();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setAuthExpiredHandler(() => {
      setUser(null);
    });
    void refreshProfile();
  }, [refreshProfile]);

  const login = useCallback(async (email: string, password: string) => {
    const tokens = await api.auth.login({ email, password });
    tokenStore.set(tokens.access_token, tokens.refresh_token);
    const profile = await api.auth.me();
    setUser(profile);
  }, []);

  const register = useCallback(
    async (data: {
      email: string;
      full_name: string;
      password: string;
      role: 'developer' | 'viewer';
    }) => {
      await api.auth.register(data);
      await login(data.email, data.password);
    },
    [login],
  );

  const logout = useCallback(async (allSessions = false) => {
    try {
      await api.auth.logout(allSessions ? null : tokenStore.getRefresh());
    } catch {
      // Clear local credentials even if server token already expired.
    } finally {
      tokenStore.clear();
      setUser(null);
    }
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refreshProfile }}>
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
