'use client';

import React, { useState } from 'react';
import { Badge, Button, DataTable, SurfacePanel } from '@ago/ui';
import { useAgoStore } from '@/lib/ago-store';
import type { SkillDomain } from '@/lib/types';

const ALL_21_DOMAINS: SkillDomain[] = [
  'Software Development',
  'Design',
  'Graphics',
  'Product',
  'Project Management',
  'QA',
  'Data',
  'AI',
  'Business',
  'Opportunity Finding',
  'Marketing',
  'Sales',
  'Finance',
  'Legal',
  'HR',
  'Operations',
  'Research',
  'Writing',
  'Education',
  'Communication',
  'Politics & Public Policy',
];

export function BrainSkillsView() {
  const { state, toggleSkillRetirement, decideSkillGapByCeo } = useAgoStore();
  const [activeDomain, setActiveDomain] = useState<SkillDomain | 'ALL'>('ALL');

  const filteredSkills =
    activeDomain === 'ALL'
      ? state.skills
      : state.skills.filter((s) => s.domain === activeDomain);

  return (
    <div className="space-y-4">
      <SurfacePanel
        id="panel-skill-domains"
        title="Company Brain — 21 Canonical Skill Domains"
        subtitle="Filter Company Brain skills by domain. Skills carry source attribution, license, and QA pass/fail telemetry."
      >
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => setActiveDomain('ALL')}
            className={`ago-btn ago-btn-sm ${
              activeDomain === 'ALL' ? 'ago-btn-primary' : 'ago-btn-secondary'
            }`}
          >
            All Domains ({state.skills.length})
          </button>
          {ALL_21_DOMAINS.map((domain) => {
            const count = state.skills.filter((s) => s.domain === domain).length;
            return (
              <button
                key={domain}
                type="button"
                onClick={() => setActiveDomain(domain)}
                className={`ago-btn ago-btn-sm ${
                  activeDomain === domain ? 'ago-btn-primary' : 'ago-btn-secondary'
                }`}
              >
                {domain} ({count})
              </button>
            );
          })}
        </div>
      </SurfacePanel>

      <SurfacePanel
        id="panel-skills-library"
        title={`Skills Library (${filteredSkills.length})`}
        subtitle="Founder can retire or restore any Company Brain skill (SKL-003)."
      >
        <DataTable
          caption="Company Brain skills library"
          getRowKey={(s) => s.id}
          rows={filteredSkills}
          columns={[
            {
              key: 'title',
              header: 'Skill',
              render: (s) => (
                <div>
                  <span className="font-semibold">{s.title}</span>
                  <div className="text-xs" style={{ color: 'var(--ago-muted)' }}>
                    {s.summaryGuide}
                  </div>
                  <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {s.sourceAttribution} · {s.license}
                  </div>
                </div>
              ),
            },
            { key: 'domain', header: 'Domain', render: (s) => <Badge tone="info">{s.domain}</Badge> },
            {
              key: 'stats',
              header: 'Injected / QA',
              mono: true,
              render: (s) => `${s.timesInjected} (${s.qaPassCount}P/${s.qaFailCount}F)`,
            },
            {
              key: 'status',
              header: 'Lifecycle',
              render: (s) => (
                <div className="flex items-center gap-2">
                  <Badge tone={s.status === 'active' ? 'success' : 'neutral'}>
                    {s.status}
                  </Badge>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void toggleSkillRetirement(s.id)}
                  >
                    {s.status === 'active' ? 'Retire' : 'Restore'}
                  </Button>
                </div>
              ),
            },
          ]}
        />
      </SurfacePanel>

      <SurfacePanel
        id="panel-skill-gaps"
        title="Detected Skill Gaps & CTO Drafts (CEO Approval Gate)"
        subtitle="Skill gaps detected during execution are drafted by CTO and gated on AI CEO approval."
      >
        <DataTable
          caption="Skill gap drafts"
          getRowKey={(g) => g.gapId}
          rows={state.skillGaps}
          columns={[
            {
              key: 'draft',
              header: 'Draft Skill',
              render: (g) => (
                <div>
                  <span className="font-semibold">{g.draftTitle}</span>
                  <div className="text-xs" style={{ color: 'var(--ago-muted)' }}>
                    {g.missingCapability}
                  </div>
                  <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    Task: {g.detectedInTask} · Drafted by {g.draftedByCto}
                  </div>
                </div>
              ),
            },
            { key: 'domain', header: 'Domain', render: (g) => <Badge tone="info">{g.domain}</Badge> },
            {
              key: 'decision',
              header: 'CEO Decision',
              render: (g) =>
                g.ceoApprovalStatus === 'pending_ceo' ? (
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => void decideSkillGapByCeo(g.gapId, true)}
                    >
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => void decideSkillGapByCeo(g.gapId, false)}
                    >
                      Deny
                    </Button>
                  </div>
                ) : (
                  <Badge
                    tone={g.ceoApprovalStatus === 'ceo_approved' ? 'success' : 'danger'}
                  >
                    {g.ceoApprovalStatus.replace('_', ' ')}
                  </Badge>
                ),
            },
          ]}
        />
      </SurfacePanel>

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-memory-records"
          title="Scoped Memory Ledger"
          subtitle="Employee, department, project, company, and episodic memories with redaction verification."
        >
          <DataTable
            caption="Scoped memory records"
            getRowKey={(m) => m.id}
            rows={state.memories}
            columns={[
              {
                key: 'scope',
                header: 'Scope',
                render: (m) => (
                  <div>
                    <Badge tone="neutral">{m.scope}</Badge>
                    <div className="mt-0.5 text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      {m.ownerLabel}
                    </div>
                  </div>
                ),
              },
              {
                key: 'summary',
                header: 'Summary & Provenance',
                render: (m) => (
                  <div>
                    <p className="text-xs">{m.summary}</p>
                    <p className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      {m.provenanceReceipt} · {m.retentionPolicy}
                    </p>
                  </div>
                ),
              },
              {
                key: 'redacted',
                header: 'Redaction',
                render: (m) => (
                  <Badge tone={m.redactionVerified ? 'success' : 'warning'}>
                    {m.redactionVerified ? 'Verified' : 'Pending'}
                  </Badge>
                ),
              },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-knowledge-graph"
          title="Company Knowledge Graph"
          subtitle="Verified facts, policies, artifacts, and decisions linked by provenance."
        >
          <div className="space-y-3">
            <DataTable
              caption="Knowledge graph nodes"
              getRowKey={(n) => n.id}
              rows={state.knowledgeNodes}
              columns={[
                { key: 'type', header: 'Type', render: (n) => <Badge tone="info">{n.nodeType}</Badge> },
                {
                  key: 'label',
                  header: 'Label & Ref',
                  render: (n) => (
                    <div>
                      <span className="font-medium text-xs">{n.label}</span>
                      <div className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                        {n.provenanceRef} · by {n.verifiedBy}
                      </div>
                    </div>
                  ),
                },
              ]}
            />
            <div>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
                Graph Relations ({state.knowledgeEdges.length})
              </h3>
              <ul className="space-y-1 text-xs ago-mono">
                {state.knowledgeEdges.map((edge) => (
                  <li
                    key={edge.id}
                    className="rounded border px-2.5 py-1.5"
                    style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-bg)' }}
                  >
                    {edge.fromId} —[{edge.relation}]→ {edge.toId}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </SurfacePanel>
      </div>
    </div>
  );
}
