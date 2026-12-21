import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PriorityBadge, StatusBadge } from '../components/StatusBadge';
import { formatDuration, formatUtcDate, priorityLabel } from '../lib/constants';
import { LoginPage } from '../pages/LoginPage';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider } from '../contexts/AuthContext';
import { ToastProvider } from '../contexts/ToastContext';

describe('StatusBadge & PriorityBadge', () => {
  it('renders formatted status labels', () => {
    render(<StatusBadge status="timed_out" />);
    expect(screen.getByText('timed out')).toBeInTheDocument();
  });

  it('renders priority level and numeric value', () => {
    render(<PriorityBadge level="critical" value={10} />);
    expect(screen.getByText(/critical/i)).toBeInTheDocument();
    expect(screen.getByText('(10)')).toBeInTheDocument();
  });
});

describe('Formatting utilities', () => {
  it('formats durations cleanly', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(450)).toBe('450 ms');
    expect(formatDuration(2350)).toBe('2.35 s');
  });

  it('maps numeric priorities to semantic levels', () => {
    expect(priorityLabel(10)).toBe('critical');
    expect(priorityLabel(8)).toBe('high');
    expect(priorityLabel(5)).toBe('medium');
    expect(priorityLabel(2)).toBe('low');
  });

  it('formats UTC dates safely', () => {
    expect(formatUtcDate(null)).toBe('—');
    expect(formatUtcDate('2027-01-15T05:00:00Z')).toBe('2027-01-15 05:00:00 UTC');
  });
});

describe('LoginPage', () => {
  it('renders sign-in form controls', () => {
    render(
      <MemoryRouter>
        <ToastProvider>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>,
    );
    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /sign in/i })).toBeInTheDocument();
  });
});
