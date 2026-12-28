/**
 * AGO Executive Design System Tokens
 *
 * Compliant with WCAG 2.1 AA contrast targets across dark ("Obsidian Slate")
 * and light ("Archival Paper") executive themes.
 *
 * Truthfulness rules enforced in tokens:
 * - VIS-002 / VIS-003: Signal Crimson (#dc2626 / #ef4444) is strictly reserved
 *   for persisted actively-running task borders, active reporting/task links,
 *   and explicit error/veto states.
 * - VIS-006: Explicit distinct visual semantics for idle, proposed, waiting,
 *   running, failed, blocked, and unknown execution states.
 * - GIT-007: Explicit "Not verified" visual semantics — never fabricated green.
 * - BUS-001: Virtual AI credits always formatted with explicit "not money" unit metadata.
 */

export type AgoThemeMode = 'dark' | 'light';

export type WorkerExecutionState =
  | 'idle'
  | 'proposed'
  | 'waiting'
  | 'running'
  | 'failed'
  | 'blocked'
  | 'unknown';

export type VerificationStatus =
  | 'verified'
  | 'not_verified'
  | 'partial'
  | 'blocked'
  | 'failed';

export interface ExecutionStateMeta {
  label: string;
  description: string;
  isPersistedActiveRun: boolean;
  dotColorDark: string;
  dotColorLight: string;
  badgeClass: string;
}

export const EXECUTION_STATE_TOKENS: Record<WorkerExecutionState, ExecutionStateMeta> = {
  running: {
    label: 'Running (Persisted Receipt)',
    description: 'Actively executing a durable database-recorded task attempt.',
    isPersistedActiveRun: true,
    dotColorDark: '#ef4444',
    dotColorLight: '#dc2626',
    badgeClass: 'ago-badge ago-badge-running',
  },
  waiting: {
    label: 'Waiting Queue / Upstream Gate',
    description: 'Assigned to stage or queue; awaiting upstream dependency or approval.',
    isPersistedActiveRun: false,
    dotColorDark: '#60a5fa',
    dotColorLight: '#2563eb',
    badgeClass: 'ago-badge ago-badge-waiting',
  },
  proposed: {
    label: 'Proposed (Unapproved)',
    description: 'Suggested by shortlist or planner; not executable until authorized.',
    isPersistedActiveRun: false,
    dotColorDark: '#38bdf8',
    dotColorLight: '#0284c7',
    badgeClass: 'ago-badge ago-badge-proposed',
  },
  idle: {
    label: 'Idle',
    description: 'Available; no active persisted execution record.',
    isPersistedActiveRun: false,
    dotColorDark: '#94a3b8',
    dotColorLight: '#475569',
    badgeClass: 'ago-badge ago-badge-idle',
  },
  blocked: {
    label: 'Blocked',
    description: 'Halted on external credential, Board gate, or Founder action.',
    isPersistedActiveRun: false,
    dotColorDark: '#fbbf24',
    dotColorLight: '#b45309',
    badgeClass: 'ago-badge ago-badge-blocked',
  },
  failed: {
    label: 'Failed (Recorded Evidence)',
    description: 'Last durable attempt failed validation, Docker test, or AI QA.',
    isPersistedActiveRun: false,
    dotColorDark: '#f87171',
    dotColorLight: '#b91c1c',
    badgeClass: 'ago-badge ago-badge-failed',
  },
  unknown: {
    label: 'Unknown Outcome (No Replay)',
    description: 'Lease expired or external write unconfirmed; requires safe operator reconciliation.',
    isPersistedActiveRun: false,
    dotColorDark: '#cbd5e1',
    dotColorLight: '#334155',
    badgeClass: 'ago-badge ago-badge-unknown',
  },
};

export interface VerificationMeta {
  label: string;
  badgeClass: string;
}

export const VERIFICATION_TOKENS: Record<VerificationStatus, VerificationMeta> = {
  verified: {
    label: 'Verified Receipt',
    badgeClass: 'ago-badge ago-badge-verified',
  },
  not_verified: {
    label: 'Not verified',
    badgeClass: 'ago-badge ago-badge-not-verified',
  },
  partial: {
    label: 'Partial (Not Proved Live)',
    badgeClass: 'ago-badge ago-badge-partial',
  },
  blocked: {
    label: 'Blocked',
    badgeClass: 'ago-badge ago-badge-blocked',
  },
  failed: {
    label: 'Failed',
    badgeClass: 'ago-badge ago-badge-failed',
  },
};

/**
 * Formats virtual AI compute credits while enforcing BUS-001 ("not money").
 */
export function formatVirtualCredits(credits: number, compact = false): string {
  const formatted = new Intl.NumberFormat('en-US', {
    maximumFractionDigits: 0,
  }).format(credits);
  return compact
    ? `${formatted} VC (not money)`
    : `${formatted} Virtual Credits (internal units · not money)`;
}
