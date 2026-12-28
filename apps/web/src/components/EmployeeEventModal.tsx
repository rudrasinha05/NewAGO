'use client';

import React from 'react';
import { Badge, Button, ExecutionStateBadge, Modal } from '@ago/ui';
import { CheckCheck, Clock, Cpu, ShieldAlert } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';

/**
 * Durable Counted Employee Event Popup Modal (VIS-010 / VIS-011).
 * Distinguishes total lifetime event count from unread events since lastReadEventSeq.
 * Acknowledging advances lastReadEventSeq without erasing lifetime history.
 */
export function EmployeeEventModal() {
  const {
    state,
    selectedEmployeeEventModalId,
    closeEmployeeEventModal,
    acknowledgeEmployeeEvents,
  } = useAgoStore();

  const node = state.nodes.find((n) => n.id === selectedEmployeeEventModalId) ?? null;
  if (!node) return null;

  const unreadCount = Math.max(0, node.lifetimeEventCount - node.lastReadEventSeq);
  const isPersistedRunning =
    node.persistedRun !== null && node.persistedRun.status === 'running';

  return (
    <Modal
      id="employee-event-modal"
      open={Boolean(node)}
      onClose={closeEmployeeEventModal}
      title={`${node.codeName} — ${node.roleTitle}`}
      subtitle={`${node.department} · Tier: ${node.tier} · Workload: ${node.workloadPct}%`}
      footer={
        <>
          <Button
            variant="secondary"
            size="sm"
            onClick={closeEmployeeEventModal}
          >
            Close
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={unreadCount === 0}
            leftIcon={<CheckCheck className="h-4 w-4" />}
            onClick={() => {
              void acknowledgeEmployeeEvents(node.id);
            }}
          >
            {unreadCount > 0
              ? `Acknowledge ${unreadCount} Unread`
              : 'All Events Read'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <ExecutionStateBadge state={node.executionState} />
          <Badge tone={isPersistedRunning ? 'danger' : 'neutral'}>
            Lifetime Events: {node.lifetimeEventCount}
          </Badge>
          <Badge tone={unreadCount > 0 ? 'info' : 'neutral'}>
            Unread: {unreadCount}
          </Badge>
          <Badge tone="neutral">
            Read Cursor: #{node.lastReadEventSeq}
          </Badge>
          {node.activeProjectTitle && (
            <Badge tone="info">Project: {node.activeProjectTitle}</Badge>
          )}
        </div>

        {isPersistedRunning && node.persistedRun && (
          <div
            className="rounded-md border p-3 text-sm"
            style={{
              borderColor: 'var(--ago-running)',
              backgroundColor: 'var(--ago-running-soft)',
            }}
          >
            <div className="flex items-center gap-2 font-semibold">
              <ShieldAlert className="h-4 w-4" style={{ color: 'var(--ago-running)' }} />
              <span>Active Persisted Run Receipt: {node.persistedRun.runId}</span>
            </div>
            <p className="mt-1 text-xs" style={{ color: 'var(--ago-muted)' }}>
              Task <span className="ago-mono">{node.persistedRun.taskId}</span> · Stage:{' '}
              {node.persistedRun.stage}
              {node.persistedRun.moduleCode ? ` (${node.persistedRun.moduleCode})` : ''} · Model:{' '}
              <span className="ago-mono">{node.persistedRun.modelUsed}</span>
            </p>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <div
            className="rounded-md border p-3"
            style={{
              borderColor: 'var(--ago-border)',
              backgroundColor: 'var(--ago-elevated)',
            }}
          >
            <h3 className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
              Core Responsibilities
            </h3>
            <p className="mt-1 text-xs leading-relaxed">{node.coreResponsibilities}</p>
          </div>
          <div
            className="rounded-md border p-3"
            style={{
              borderColor: 'var(--ago-border)',
              backgroundColor: 'var(--ago-elevated)',
            }}
          >
            <h3 className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
              Escalation Threshold & Skills
            </h3>
            <p className="mt-1 text-xs leading-relaxed">{node.escalationThreshold}</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {node.skills.map((skill) => (
                <span key={skill} className="ago-badge ago-badge-tone-neutral ago-mono text-[11px]">
                  {skill}
                </span>
              ))}
            </div>
          </div>
        </div>

        <section aria-label="Durable employee event ledger">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
            Durable Event Log (Lifetime preserved across acknowledgement)
          </h3>
          {node.events.length === 0 ? (
            <p className="text-xs" style={{ color: 'var(--ago-subtle)' }}>
              No durable events recorded yet for this node.
            </p>
          ) : (
            <ul className="space-y-2">
              {node.events.map((evt) => {
                const isUnread = evt.seq > node.lastReadEventSeq;
                return (
                  <li
                    key={evt.eventId}
                    className="rounded-md border p-3 text-xs"
                    style={{
                      borderColor: isUnread ? 'var(--ago-accent)' : 'var(--ago-border)',
                      backgroundColor: isUnread ? 'var(--ago-accent-soft)' : 'var(--ago-bg)',
                    }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold">
                        #{evt.seq} · {evt.transition}
                        {isUnread ? ' (Unread)' : ''}
                      </span>
                      <span className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                        <Clock className="mr-1 inline h-3 w-3" aria-hidden="true" />
                        {new Date(evt.timestamp).toLocaleString()}
                      </span>
                    </div>
                    <p className="mt-1 leading-relaxed">{evt.summary}</p>
                    <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px]" style={{ color: 'var(--ago-muted)' }}>
                      <span>Project: {evt.projectTitle}</span>
                      <span className="ago-mono">Receipt: {evt.receiptId}</span>
                      {evt.modelUsed && (
                        <span className="ago-mono inline-flex items-center gap-1">
                          <Cpu className="h-3 w-3" aria-hidden="true" />
                          {evt.modelUsed}
                        </span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {node.history.length > 0 && (
          <section aria-label="Employee execution history">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
              Attempt History ({node.history.length})
            </h3>
            <ul className="space-y-1.5">
              {node.history.map((h) => (
                <li
                  key={h.attemptId}
                  className="flex flex-wrap items-center justify-between gap-2 rounded border px-3 py-2 text-xs"
                  style={{ borderColor: 'var(--ago-border)' }}
                >
                  <div>
                    <span className="font-medium">{h.taskTitle}</span>{' '}
                    <span style={{ color: 'var(--ago-subtle)' }}>
                      ({h.projectTitle} · {h.stage})
                    </span>
                  </div>
                  <div className="flex items-center gap-2 ago-mono text-[11px]">
                    <Badge
                      tone={
                        h.qaVerdict === 'PASS'
                          ? 'success'
                          : h.qaVerdict === 'FAIL'
                          ? 'danger'
                          : 'neutral'
                      }
                    >
                      QA: {h.qaVerdict}
                    </Badge>
                    <span>{h.virtualCredits} VC</span>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Modal>
  );
}
