'use client';

import React, { useState } from 'react';
import { Badge, Button, DataTable, SurfacePanel, VirtualCreditTag } from '@ago/ui';
import { Gavel, ShieldAlert, ShieldCheck } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';

export function BoardGovernanceView() {
  const {
    state,
    drafts,
    updateDraft,
    overrideBoardVeto,
    reviseDeniedBoardProposal,
    toggleCeoCharter,
  } = useAgoStore();

  const [charterReason, setCharterReason] = useState('');

  return (
    <div className="space-y-4">
      <SurfacePanel
        id="panel-ceo-charter"
        title="CEO Operational Charter (ORG-013 / ACC-119)"
        subtitle="Human-revocable delegation boundary governing autonomous execution."
        activePersistedRun={state.ceoCharter?.status === 'revoked'}
        actions={
          state.ceoCharter ? (
            <Button
              size="sm"
              variant={state.ceoCharter.status === 'active' ? 'danger' : 'primary'}
              leftIcon={
                state.ceoCharter.status === 'active' ? (
                  <ShieldAlert className="h-3.5 w-3.5" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5" />
                )
              }
              onClick={() => void toggleCeoCharter(charterReason)}
            >
              {state.ceoCharter.status === 'active'
                ? 'Revoke CEO Charter'
                : 'Reinstate CEO Charter'}
            </Button>
          ) : undefined
        }
      >
        {!state.ceoCharter ? (
          <p className="text-xs py-2" style={{ color: 'var(--ago-subtle)' }}>
            No CEO Operational Charter issued yet.
          </p>
        ) : (
          <>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
                <div style={{ color: 'var(--ago-muted)' }}>Charter Status</div>
                <div className="mt-1">
                  <Badge tone={state.ceoCharter.status === 'active' ? 'success' : 'danger'}>
                    {state.ceoCharter.status.toUpperCase()}
                  </Badge>
                </div>
                <div className="mt-1 ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                  {state.ceoCharter.charterId} · Holder: {state.ceoCharter.holderName}
                </div>
              </div>
              <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
                <div style={{ color: 'var(--ago-muted)' }}>Delegated Virtual Credit Limit</div>
                <div className="mt-1">
                  <VirtualCreditTag credits={state.ceoCharter.virtualCreditsUsed} compact />
                </div>
                <div className="mt-1 text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                  Ceiling: {state.ceoCharter.virtualCreditCeiling.toLocaleString()} VC (not money)
                </div>
              </div>
              <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
                <label htmlFor="charter-reason" className="ago-label">
                  Revocation / Audit Note
                </label>
                <input
                  id="charter-reason"
                  className="ago-input"
                  value={charterReason}
                  onChange={(e) => setCharterReason(e.target.value)}
                  placeholder="Optional reason for charter toggle"
                />
              </div>
            </div>
            {state.ceoCharter.revokedReason && (
              <p className="mt-3 rounded border px-3 py-2 text-xs" style={{ borderColor: 'var(--ago-running)', backgroundColor: 'var(--ago-running-soft)' }}>
                Revoked Reason: {state.ceoCharter.revokedReason}
              </p>
            )}
          </>
        )}
      </SurfacePanel>

      <SurfacePanel
        id="panel-board-proposals"
        title="5-Seat Board Debate, Veto & Founder Override (ORG-009 / ORG-010)"
        subtitle="Security/Constitution vetoes cannot be bypassed; eligible Finance/Quality vetoes require explicit Founder justification."
      >
        <div className="space-y-4">
          {state.boardProposals.map((prop) => (
            <article
              key={prop.id}
              className="rounded-md border p-4 space-y-3"
              style={{
                borderColor:
                  prop.status === 'denied_revising' ? 'var(--ago-warning)' : 'var(--ago-border)',
                backgroundColor: 'var(--ago-bg)',
              }}
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold">{prop.projectTitle}</h3>
                  <p className="mt-0.5 text-xs" style={{ color: 'var(--ago-muted)' }}>
                    {prop.scopeSummary}
                  </p>
                  <p className="mt-1 ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    Revision {prop.revisionNumber}/{prop.maxRevisionsPerCycle} · Submitted by{' '}
                    {prop.submittedByPm}
                  </p>
                </div>
                <Badge
                  tone={
                    prop.status === 'approved'
                      ? 'success'
                      : prop.status === 'founder_overridden'
                      ? 'info'
                      : 'warning'
                  }
                >
                  {prop.status.replace('_', ' ')}
                </Badge>
              </div>

              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
                {prop.votes.map((vote) => (
                  <div
                    key={vote.seatId}
                    className="rounded border p-2.5 text-xs"
                    style={{
                      borderColor:
                        vote.vote === 'DENY' ? 'var(--ago-running)' : 'var(--ago-border)',
                      backgroundColor: 'var(--ago-surface)',
                    }}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-semibold">{vote.seatCode}</span>
                      <Badge
                        tone={
                          vote.vote === 'APPROVE'
                            ? 'success'
                            : vote.vote === 'DENY'
                            ? 'danger'
                            : 'neutral'
                        }
                      >
                        {vote.vote}
                      </Badge>
                    </div>
                    <div className="mt-0.5 text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      {vote.domain}
                    </div>
                    <p className="mt-1 text-[11px] leading-snug">{vote.reason}</p>
                  </div>
                ))}
              </div>

              {prop.status === 'denied_revising' && (
                <div className="flex flex-wrap items-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ago-border)' }}>
                  <div className="min-w-[240px] flex-1">
                    <label htmlFor={`override-${prop.id}`} className="ago-label">
                      Founder Override Justification (persisted draft)
                    </label>
                    <input
                      id={`override-${prop.id}`}
                      className="ago-input"
                      value={drafts.vetoOverrideReason}
                      onChange={(e) => updateDraft('vetoOverrideReason', e.target.value)}
                      placeholder="Explicit justification to override eligible Finance/Quality veto..."
                    />
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void reviseDeniedBoardProposal(prop.id)}
                  >
                    PM Revise & Re-Vote
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={!drafts.vetoOverrideReason.trim()}
                    leftIcon={<Gavel className="h-3.5 w-3.5" />}
                    onClick={() => void overrideBoardVeto(prop.id, drafts.vetoOverrideReason)}
                  >
                    Record Founder Override
                  </Button>
                </div>
              )}

              {prop.founderOverrideEvidence && (
                <p className="rounded border px-3 py-2 text-xs" style={{ borderColor: 'var(--ago-accent)', backgroundColor: 'var(--ago-accent-soft)' }}>
                  <strong>Founder Override Recorded:</strong>{' '}
                  {prop.founderOverrideEvidence.justification}
                </p>
              )}
            </article>
          ))}
        </div>
      </SurfacePanel>

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-constitution"
          title="Immutable Constitution"
          subtitle="Supreme precedence laws enforced across every module."
        >
          <DataTable
            caption="Immutable constitution rules"
            getRowKey={(r) => r.articleCode}
            rows={state.constitution}
            columns={[
              { key: 'code', header: 'Article', mono: true, render: (r) => r.articleCode },
              {
                key: 'law',
                header: 'Title & Law',
                render: (r) => (
                  <div>
                    <div className="font-semibold">{r.title}</div>
                    <p className="text-xs" style={{ color: 'var(--ago-muted)' }}>
                      {r.immutableLaw}
                    </p>
                  </div>
                ),
              },
              {
                key: 'status',
                header: 'Enforced',
                render: (r) => (
                  <Badge tone={r.enforcedAcrossModules ? 'success' : 'warning'}>
                    {r.enforcedAcrossModules ? 'Yes' : 'Pending'}
                  </Badge>
                ),
              },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-dna-profile"
          title="Company DNA Profile"
          subtitle="Subordinate to immutable Constitution articles."
        >
          <DataTable
            caption="Company DNA directives"
            getRowKey={(d) => d.id}
            rows={state.dnaProfile}
            columns={[
              { key: 'cat', header: 'Category', render: (d) => <span className="font-semibold">{d.category}</span> },
              { key: 'dir', header: 'Directive', render: (d) => <span className="text-xs">{d.directive}</span> },
              { key: 'sub', header: 'Under', mono: true, render: (d) => d.subordinateToArticle },
            ]}
          />
        </SurfacePanel>
      </div>
    </div>
  );
}
