'use client';

import React, { useState } from 'react';
import {
  Badge,
  Button,
  DataTable,
  SurfacePanel,
  VerificationBadge,
  VirtualCreditTag,
} from '@ago/ui';
import { ArrowLeftRight, CheckCircle2, Plus } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';
import type { PipelineStepStatus } from '@/lib/types';

function stepTone(status: PipelineStepStatus): 'success' | 'danger' | 'warning' | 'info' | 'neutral' {
  switch (status) {
    case 'verified_pass':
      return 'success';
    case 'running':
      return 'danger';
    case 'awaiting_founder':
      return 'warning';
    case 'failed':
      return 'danger';
    case 'pending':
      return 'info';
    case 'not_verified':
    default:
      return 'neutral';
  }
}

export function ProjectsView() {
  const {
    state,
    drafts,
    updateDraft,
    submitProjectBrief,
    approveModulePlan,
    triggerBackupPmHandover,
  } = useAgoStore();

  const [selectedProjectId, setSelectedProjectId] = useState<string>(
    state.projects[0]?.id ?? ''
  );

  const selectedProject =
    state.projects.find((p) => p.id === selectedProjectId) ?? state.projects[0];

  const handleCreateBrief = async (e: React.FormEvent) => {
    e.preventDefault();
    const newId = await submitProjectBrief();
    if (newId) setSelectedProjectId(newId);
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-3">
        <SurfacePanel
          id="panel-projects-portfolio"
          title="Projects Portfolio"
          subtitle="Truthful GitHub, CI, PR, release & income verification badges (GIT-007)."
          className="lg:col-span-2"
        >
          {state.projects.length === 0 ? (
            <p className="text-xs py-4" style={{ color: 'var(--ago-subtle)' }}>
              No projects yet
            </p>
          ) : (
            <DataTable
              caption="Governed AGO projects portfolio"
              getRowKey={(p) => p.id}
              rows={state.projects}
              selectedRowKey={selectedProject?.id}
              onRowSelect={(p) => setSelectedProjectId(p.id)}
              columns={[
                {
                  key: 'title',
                  header: 'Project',
                  render: (p) => (
                    <div>
                      <span className="font-semibold">{p.title}</span>
                      <div className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                        {p.queueCode} · Stage: {p.lifecycleStage}
                      </div>
                    </div>
                  ),
                },
                {
                  key: 'pm',
                  header: 'PM / Backup',
                  render: (p) => (
                    <span className="text-xs">
                      {p.accountablePmName}{' '}
                      <span style={{ color: 'var(--ago-subtle)' }}>
                        (bk: {p.backupPmName})
                      </span>
                    </span>
                  ),
                },
                {
                  key: 'github',
                  header: 'GitHub CI',
                  render: (p) => <VerificationBadge status={p.githubCiChecksStatus} />,
                },
                {
                  key: 'release',
                  header: 'Release',
                  render: (p) => <VerificationBadge status={p.releaseLifecycleStatus} />,
                },
                {
                  key: 'credits',
                  header: 'Compute',
                  align: 'right',
                  render: (p) => <VirtualCreditTag credits={p.virtualCreditsSpent} compact />,
                },
              ]}
            />
          )}
        </SurfacePanel>

        <SurfacePanel
          id="panel-new-project-brief"
          title="Submit Governed Brief"
          subtitle="Drafts persist safely across telemetry refreshes (VIS-014)."
        >
          <form onSubmit={(e) => void handleCreateBrief(e)} className="space-y-3">
            <div>
              <label htmlFor="brief-title" className="ago-label">
                Project Title
              </label>
              <input
                id="brief-title"
                className="ago-input"
                value={drafts.projectBriefTitle}
                onChange={(e) => updateDraft('projectBriefTitle', e.target.value)}
                placeholder="e.g., CampusFlow Lite"
                required
              />
            </div>
            <div>
              <label htmlFor="brief-summary" className="ago-label">
                Brief Summary
              </label>
              <textarea
                id="brief-summary"
                rows={3}
                className="ago-textarea"
                value={drafts.projectBriefSummary}
                onChange={(e) => updateDraft('projectBriefSummary', e.target.value)}
                placeholder="Describe goal, user problem, and pilot scope..."
                required
              />
            </div>
            <div>
              <label htmlFor="brief-modules" className="ago-label">
                Planned Modules (comma-separated)
              </label>
              <input
                id="brief-modules"
                className="ago-input ago-mono"
                value={drafts.projectBriefModules}
                onChange={(e) => updateDraft('projectBriefModules', e.target.value)}
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              leftIcon={<Plus className="h-3.5 w-3.5" />}
            >
              Register Governed Project
            </Button>
          </form>
        </SurfacePanel>
      </div>

      {selectedProject && (
        <SurfacePanel
          id="panel-project-pipeline"
          title={`${selectedProject.title} — Prototype & Integration Pipeline`}
          subtitle={selectedProject.briefSummary}
          actions={
            <>
              {!selectedProject.modulePlanApprovedByFounder && (
                <Button
                  size="sm"
                  variant="primary"
                  leftIcon={<CheckCircle2 className="h-3.5 w-3.5" />}
                  onClick={() => void approveModulePlan(selectedProject.id)}
                >
                  Approve Module Plan (PROJ-016)
                </Button>
              )}
              <Button
                size="sm"
                variant="secondary"
                leftIcon={<ArrowLeftRight className="h-3.5 w-3.5" />}
                onClick={() => void triggerBackupPmHandover(selectedProject.id)}
              >
                Trigger Backup PM Handover
              </Button>
            </>
          }
        >
          <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
              <div style={{ color: 'var(--ago-muted)' }}>GitHub Repo Binding</div>
              <div className="mt-1 ago-mono font-semibold">
                {selectedProject.githubRepoBinding ?? 'Unbound (Not verified)'}
              </div>
            </div>
            <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
              <div style={{ color: 'var(--ago-muted)' }}>Commit SHA / CI</div>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <span className="ago-mono">{selectedProject.githubCommitSha ?? 'None'}</span>
                <VerificationBadge status={selectedProject.githubCiChecksStatus} />
              </div>
            </div>
            <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
              <div style={{ color: 'var(--ago-muted)' }}>Commercial Income (USD)</div>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <span className="ago-mono font-semibold">
                  ${selectedProject.verifiedCommercialIncomeUsd}
                </span>
                <VerificationBadge status={selectedProject.incomeVerification} />
              </div>
            </div>
            <div className="rounded-md border p-3 text-xs" style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}>
              <div style={{ color: 'var(--ago-muted)' }}>Accountable PM</div>
              <div className="mt-1 font-semibold">
                {selectedProject.accountablePmName}{' '}
                <span className="font-normal" style={{ color: 'var(--ago-subtle)' }}>
                  (Backup: {selectedProject.backupPmName})
                </span>
              </div>
            </div>
          </div>

          <div className="mb-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {selectedProject.pipelineSteps.map((step) => (
              <div
                key={step.key}
                className="rounded-md border p-3 text-xs"
                style={{
                  borderColor:
                    step.status === 'running' ? 'var(--ago-running)' : 'var(--ago-border)',
                  backgroundColor: 'var(--ago-bg)',
                }}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-semibold">{step.title}</span>
                  {step.status === 'not_verified' ? (
                    <VerificationBadge status="not_verified" />
                  ) : (
                    <Badge tone={stepTone(step.status)}>
                      {step.status.replace('_', ' ')}
                    </Badge>
                  )}
                </div>
                <p className="mt-1" style={{ color: 'var(--ago-muted)' }}>
                  {step.evidenceNote}
                </p>
                <p className="mt-1 text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                  Owner: {step.ownerRole}
                </p>
              </div>
            ))}
          </div>

          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ago-muted)' }}>
            Additive Module Units ({selectedProject.modules.length})
          </h3>
          <DataTable
            caption="Project additive module units"
            getRowKey={(m) => m.moduleCode}
            rows={selectedProject.modules}
            columns={[
              {
                key: 'code',
                header: 'Module',
                mono: true,
                render: (m) => (
                  <div>
                    <span className="font-semibold">{m.moduleCode}</span>
                    <div className="text-[11px] font-sans" style={{ color: 'var(--ago-subtle)' }}>
                      {m.title}
                    </div>
                  </div>
                ),
              },
              {
                key: 'priority',
                header: 'Priority',
                render: (m) => <Badge tone={m.priority === 'P0' ? 'warning' : 'neutral'}>{m.priority}</Badge>,
              },
              {
                key: 'docker',
                header: 'Docker Tests',
                render: (m) =>
                  m.dockerTestStatus === 'not_run' ? (
                    <VerificationBadge status="not_verified" customLabel="Not run" />
                  ) : (
                    <Badge tone={m.dockerTestStatus === 'passed' ? 'success' : 'danger'}>
                      {m.dockerTestStatus} ({m.dockerTestCases})
                    </Badge>
                  ),
              },
              {
                key: 'qa',
                header: 'AI QA',
                render: (m) => (
                  <Badge
                    tone={
                      m.aiQaVerdict === 'PASS'
                        ? 'success'
                        : m.aiQaVerdict === 'FAIL'
                        ? 'danger'
                        : 'neutral'
                    }
                  >
                    {m.aiQaVerdict}
                  </Badge>
                ),
              },
              {
                key: 'regression',
                header: 'No-Regression',
                render: (m) =>
                  m.integratedVersion ? (
                    <Badge tone={m.noRegressionPassed ? 'success' : 'danger'}>
                      {m.integratedVersion}
                    </Badge>
                  ) : (
                    <VerificationBadge status="not_verified" />
                  ),
              },
            ]}
          />
        </SurfacePanel>
      )}
    </div>
  );
}
