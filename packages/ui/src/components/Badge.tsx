import React from 'react';
import {
  EXECUTION_STATE_TOKENS,
  VERIFICATION_TOKENS,
  formatVirtualCredits,
  type VerificationStatus,
  type WorkerExecutionState,
} from '../tokens';

export interface BadgeProps {
  tone?: 'neutral' | 'info' | 'success' | 'warning' | 'danger';
  children: React.ReactNode;
  className?: string;
  title?: string;
  id?: string;
}

export function Badge({
  tone = 'neutral',
  children,
  className = '',
  title,
  id,
}: BadgeProps) {
  return (
    <span id={id} title={title} className={`ago-badge ago-badge-tone-${tone} ${className}`.trim()}>
      {children}
    </span>
  );
}

export interface ExecutionStateBadgeProps {
  state: WorkerExecutionState;
  compact?: boolean;
  className?: string;
}

export function ExecutionStateBadge({
  state,
  compact = false,
  className = '',
}: ExecutionStateBadgeProps) {
  const meta = EXECUTION_STATE_TOKENS[state];
  return (
    <span
      className={`${meta.badgeClass} ${className}`.trim()}
      title={meta.description}
      data-execution-state={state}
      data-persisted-active={meta.isPersistedActiveRun ? 'true' : 'false'}
    >
      <span className="ago-status-dot" aria-hidden="true" />
      <span>{compact ? state.toUpperCase() : meta.label}</span>
    </span>
  );
}

export interface VerificationBadgeProps {
  status: VerificationStatus;
  customLabel?: string;
  className?: string;
}

/**
 * GIT-007 compliant verification badge: explicitly renders "Not verified"
 * instead of fabricating green checkmarks for unverified GitHub, CI, PR, or release items.
 */
export function VerificationBadge({
  status,
  customLabel,
  className = '',
}: VerificationBadgeProps) {
  const meta = VERIFICATION_TOKENS[status];
  return (
    <span
      className={`${meta.badgeClass} ${className}`.trim()}
      data-verification-status={status}
    >
      {customLabel ?? meta.label}
    </span>
  );
}

export interface VirtualCreditTagProps {
  credits: number;
  compact?: boolean;
  className?: string;
}

/**
 * BUS-001 compliant virtual credit display: explicitly labels internal AI compute units as "not money".
 */
export function VirtualCreditTag({
  credits,
  compact = false,
  className = '',
}: VirtualCreditTagProps) {
  return (
    <span
      className={`ago-credit-tag ${className}`.trim()}
      title="Internal AGO virtual AI compute credits. Never treated as real money, customer invoices, or transferable provider quota."
    >
      {formatVirtualCredits(credits, compact)}
    </span>
  );
}
