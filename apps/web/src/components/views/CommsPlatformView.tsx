'use client';

import React, { useState } from 'react';
import { Badge, Button, DataTable, MetricStrip, SurfacePanel } from '@ago/ui';
import { Send } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';

export function CommsPlatformView() {
  const { state, drafts, updateDraft, postGroundedChatMessage } = useAgoStore();
  const [projectRef, setProjectRef] = useState(
    state.projects[0]?.title ?? 'AdmissionFlow'
  );
  const [receiptRef, setReceiptRef] = useState('rcpt-founder-note');

  const handleSendChat = (e: React.FormEvent) => {
    e.preventDefault();
    if (!drafts.chatDraftBody.trim()) return;
    void postGroundedChatMessage(drafts.chatDraftBody, projectRef, receiptRef);
  };

  return (
    <div className="space-y-4">
      <MetricStrip
        ariaLabel="Platform outbox and communications telemetry"
        items={[
          {
            id: 'comms-chat-count',
            label: 'Company Chat Messages',
            value: state.companyChat.length,
            detail: 'Tenant-visible, grounded to receipts',
          },
          {
            id: 'comms-private-reports',
            label: 'Private Manager Reports',
            value: state.privateManagerReports.length,
            detail: 'Isolated escalation channel (VIS-015)',
          },
          {
            id: 'comms-outbox-backlog',
            label: 'Outbox Backlog',
            value: state.outboxBacklogCount,
            detail: 'Durable PostgreSQL transactional outbox',
          },
          {
            id: 'comms-outbox-dlq',
            label: 'Outbox Dead-Letter',
            value: state.outboxDeadLetterCount,
            detail: 'Requires operator inspection if > 0',
          },
        ]}
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-company-chat"
          title="Company Chat (Tenant-Visible · Grounded)"
          subtitle="Public executive channel separated from private manager escalation reports."
        >
          <form onSubmit={handleSendChat} className="mb-4 space-y-2.5">
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <label htmlFor="chat-project" className="ago-label">
                  Grounded Project
                </label>
                <select
                  id="chat-project"
                  className="ago-select"
                  value={projectRef}
                  onChange={(e) => setProjectRef(e.target.value)}
                >
                  {state.projects.map((p) => (
                    <option key={p.id} value={p.title}>
                      {p.title}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="chat-receipt" className="ago-label">
                  Receipt Reference
                </label>
                <input
                  id="chat-receipt"
                  className="ago-input ago-mono"
                  value={receiptRef}
                  onChange={(e) => setReceiptRef(e.target.value)}
                />
              </div>
            </div>
            <div>
              <label htmlFor="chat-body" className="ago-label">
                Message Draft (persisted across refreshes)
              </label>
              <div className="flex gap-2">
                <input
                  id="chat-body"
                  className="ago-input"
                  value={drafts.chatDraftBody}
                  onChange={(e) => updateDraft('chatDraftBody', e.target.value)}
                  placeholder="Post grounded directive to Company Chat..."
                />
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  leftIcon={<Send className="h-3.5 w-3.5" />}
                >
                  Post
                </Button>
              </div>
            </div>
          </form>

          <ul className="space-y-2">
            {state.companyChat.map((msg) => (
              <li
                key={msg.id}
                className="rounded-md border p-3 text-xs"
                style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-bg)' }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold">
                    {msg.senderName}{' '}
                    <span className="font-normal" style={{ color: 'var(--ago-subtle)' }}>
                      ({msg.senderRole})
                    </span>
                  </span>
                  <span className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {new Date(msg.timestamp).toLocaleString()}
                  </span>
                </div>
                <p className="mt-1 leading-relaxed">{msg.body}</p>
                <div className="mt-1.5 flex flex-wrap gap-2 ago-mono text-[11px]">
                  <Badge tone="info">Project: {msg.groundedProjectRef}</Badge>
                  <Badge tone="neutral">Receipt: {msg.groundedReceiptRef}</Badge>
                </div>
              </li>
            ))}
          </ul>
        </SurfacePanel>

        <SurfacePanel
          id="panel-private-reports"
          title="Private Manager Reports (Escalation-Only Channel)"
          subtitle="Employee blocker, doubt, module-done, and phase-done reports routed privately to reporting managers."
        >
          <ul className="space-y-2">
            {state.privateManagerReports.map((rep) => (
              <li
                key={rep.id}
                className="rounded-md border p-3 text-xs"
                style={{
                  borderColor:
                    rep.reportType === 'blocker' ? 'var(--ago-warning)' : 'var(--ago-border)',
                  backgroundColor: 'var(--ago-bg)',
                }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Badge
                    tone={
                      rep.reportType === 'blocker'
                        ? 'warning'
                        : rep.reportType === 'doubt'
                        ? 'info'
                        : 'success'
                    }
                  >
                    {rep.reportType}
                  </Badge>
                  <span className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {rep.receiptRef}
                  </span>
                </div>
                <p className="mt-1 font-medium">
                  {rep.fromEmployeeName} → {rep.toManagerName}{' '}
                  <span style={{ color: 'var(--ago-subtle)' }}>({rep.projectTitle})</span>
                </p>
                <p className="mt-1 leading-relaxed" style={{ color: 'var(--ago-muted)' }}>
                  {rep.summary}
                </p>
              </li>
            ))}
          </ul>
        </SurfacePanel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-marketplace"
          title="Internal Marketplace & Reusable Assets"
          subtitle="Governed agent templates, workflows, skill packs, datasets, and SDK contracts."
        >
          <DataTable
            caption="Internal marketplace assets"
            getRowKey={(a) => a.id}
            rows={state.marketplaceAssets}
            columns={[
              {
                key: 'title',
                header: 'Asset',
                render: (a) => (
                  <div>
                    <span className="font-semibold">{a.title}</span>
                    <div className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      v{a.version} · {a.publisherDept} · {a.license}
                    </div>
                  </div>
                ),
              },
              { key: 'kind', header: 'Kind', render: (a) => <Badge tone="info">{a.assetKind}</Badge> },
              {
                key: 'approval',
                header: 'Status',
                render: (a) => (
                  <Badge tone={a.approvalStatus === 'approved_internal' ? 'success' : 'warning'}>
                    {a.approvalStatus === 'approved_internal' ? 'Approved' : 'Review'}
                  </Badge>
                ),
              },
              { key: 'reuses', header: 'Reuses', mono: true, align: 'right', render: (a) => a.reusesCount },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-api-platform"
          title="Versioned API Platform Contracts (v1)"
          subtitle="Bounded-context HTTP routes with RBAC scopes."
        >
          <DataTable
            caption="Versioned API platform endpoints"
            getRowKey={(e) => e.id}
            rows={state.apiEndpoints}
            columns={[
              {
                key: 'method',
                header: 'Method',
                mono: true,
                render: (e) => (
                  <Badge tone={e.method === 'GET' ? 'info' : 'warning'}>
                    {e.method}
                  </Badge>
                ),
              },
              { key: 'path', header: 'Path', mono: true, render: (e) => e.path },
              { key: 'context', header: 'Context', render: (e) => e.boundedContext },
              { key: 'rbac', header: 'RBAC Scope', mono: true, render: (e) => e.rbacScope },
            ]}
          />
        </SurfacePanel>
      </div>
    </div>
  );
}
