'use client';

import React, { useState } from 'react';
import { Badge, Button, DataTable, SurfacePanel } from '@ago/ui';
import { CheckSquare, Lock, UserCheck } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';

export function WorkforceView() {
  const {
    state,
    approveOrg016Rows,
    overrideWorkforceAssignment,
    updateFounderAssistant,
  } = useAgoStore();

  const [selectedProposalIds, setSelectedProposalIds] = useState<string[]>([]);
  const [assistantName, setAssistantName] = useState(state.founderAssistant?.customName ?? '');
  const [assistantModel, setAssistantModel] = useState(state.founderAssistant?.selectedModel ?? '');

  const employees = state.nodes.filter(
    (n) => n.tier === 'employee' || n.tier === 'manager'
  );

  const toggleRow = (id: string) => {
    setSelectedProposalIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  return (
    <div className="space-y-4">
      <SurfacePanel
        id="panel-org016"
        title="ORG-016 Designation & Reporting Alignment Queue"
        subtitle="Explicit Founder approval required before role/manager changes apply. Employee history & IDs are always preserved."
        actions={
          <Button
            size="sm"
            variant="primary"
            disabled={selectedProposalIds.length === 0}
            leftIcon={<CheckSquare className="h-3.5 w-3.5" />}
            onClick={() => {
              void approveOrg016Rows(selectedProposalIds);
              setSelectedProposalIds([]);
            }}
          >
            Approve Selected ({selectedProposalIds.length})
          </Button>
        }
      >
        <DataTable
          caption="ORG-016 alignment proposals"
          getRowKey={(r) => r.proposalId}
          rows={state.org016Proposals}
          columns={[
            {
              key: 'select',
              header: 'Select',
              render: (r) => (
                <input
                  type="checkbox"
                  aria-label={`Select ORG-016 row for ${r.employeeName}`}
                  disabled={r.status === 'approved_applied'}
                  checked={selectedProposalIds.includes(r.proposalId)}
                  onChange={() => toggleRow(r.proposalId)}
                />
              ),
            },
            {
              key: 'emp',
              header: 'Employee',
              render: (r) => (
                <div>
                  <span className="font-semibold">{r.employeeName}</span>
                  <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {r.proposedDepartment}
                  </div>
                </div>
              ),
            },
            {
              key: 'designation',
              header: 'Designation Change',
              render: (r) => (
                <span className="text-xs">
                  {r.currentDesignation} → <strong>{r.proposedDesignation}</strong>
                </span>
              ),
            },
            {
              key: 'manager',
              header: 'Reporting Manager',
              render: (r) => (
                <span className="text-xs">
                  {r.currentManagerName} → <strong>{r.proposedManagerName}</strong>
                </span>
              ),
            },
            {
              key: 'status',
              header: 'Status',
              render: (r) => (
                <Badge tone={r.status === 'approved_applied' ? 'success' : 'warning'}>
                  {r.status === 'approved_applied' ? 'Approved & Applied' : 'Pending Founder'}
                </Badge>
              ),
            },
          ]}
        />
      </SurfacePanel>

      <div className="grid gap-4 lg:grid-cols-3">
        <SurfacePanel
          id="panel-mgr-history"
          title="Workforce Manager Decision History (MGR-001..004)"
          subtitle="Assignment rationale, QA pass rate, workload snapshot, and Founder override."
          className="lg:col-span-2"
        >
          <DataTable
            caption="Workforce Manager assignment history"
            getRowKey={(d) => d.decisionId}
            rows={state.workforceDecisions}
            columns={[
              {
                key: 'project',
                header: 'Project / Stage',
                render: (d) => (
                  <div>
                    <span className="font-semibold">{d.projectTitle}</span>
                    <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      {d.stage}
                    </div>
                  </div>
                ),
              },
              {
                key: 'assignee',
                header: 'Assigned',
                render: (d) => (
                  <div>
                    <span className="font-medium">{d.assignedEmployeeName}</span>{' '}
                    {d.overriddenByFounder && (
                      <Badge tone="info">Founder Override</Badge>
                    )}
                    <p className="mt-0.5 text-[11px]" style={{ color: 'var(--ago-muted)' }}>
                      {d.reason}
                    </p>
                  </div>
                ),
              },
              {
                key: 'metrics',
                header: 'QA / Load',
                mono: true,
                render: (d) => (
                  <span className="text-xs">
                    {d.pastQaPassRatePct}% / {d.workloadAtAssignmentPct}%
                  </span>
                ),
              },
              {
                key: 'override',
                header: 'Override',
                render: (d) => (
                  <select
                    aria-label={`Override assignment for ${d.projectTitle} ${d.stage}`}
                    className="ago-select text-xs"
                    value={d.assignedEmployeeId}
                    onChange={(e) =>
                      void overrideWorkforceAssignment(d.decisionId, e.target.value)
                    }
                  >
                    {employees.map((emp) => (
                      <option key={emp.id} value={emp.id}>
                        {emp.codeName} ({emp.roleTitle})
                      </option>
                    ))}
                  </select>
                ),
              },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-founder-assistant"
          title="Isolated Founder Assistant (MGR-004)"
          subtitle="Strictly private to Founder. Workforce Manager access is permanently blocked."
        >
          <div className="space-y-3">
            <div className="flex flex-wrap gap-2">
              <Badge tone="success">
                <Lock className="h-3 w-3" aria-hidden="true" />
                Founder-Only Isolation
              </Badge>
              <Badge tone="neutral">WFM Access Blocked</Badge>
            </div>
            <div>
              <label htmlFor="fa-name" className="ago-label">
                Custom Assistant Name
              </label>
              <input
                id="fa-name"
                className="ago-input"
                value={assistantName}
                onChange={(e) => setAssistantName(e.target.value)}
              />
            </div>
            <div>
              <label htmlFor="fa-model" className="ago-label">
                Dedicated Model
              </label>
              <select
                id="fa-model"
                className="ago-select"
                value={assistantModel}
                onChange={(e) => setAssistantModel(e.target.value)}
              >
                <option value="qwen2.5-coder:3b (Ollama Local)">qwen2.5-coder:3b (Ollama Local)</option>
                <option value="gpt-4o (OpenAI)">gpt-4o (OpenAI)</option>
                <option value="claude-3.7-sonnet (Claude)">claude-3.7-sonnet (Claude)</option>
                <option value="gemini-2.5-pro (Gemini)">gemini-2.5-pro (Gemini)</option>
              </select>
            </div>
            <Button
              size="sm"
              variant="primary"
              leftIcon={<UserCheck className="h-3.5 w-3.5" />}
              onClick={() => void updateFounderAssistant(assistantName, assistantModel)}
            >
              Save Founder Assistant
            </Button>
          </div>
        </SurfacePanel>
      </div>
    </div>
  );
}
