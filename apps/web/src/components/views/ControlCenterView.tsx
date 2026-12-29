'use client';

import React from 'react';
import {
  Badge,
  Button,
  DataTable,
  ExecutionStateBadge,
  MetricStrip,
  SurfacePanel,
  VirtualCreditTag,
} from '@ago/ui';
import { useAgoStore } from '@/lib/ago-store';
import { CompanyBrain3D } from '../CompanyBrain3D';

export function ControlCenterView() {
  const {
    state,
    advanceProjectStep,
    openEmployeeEventModal,
  } = useAgoStore();

  const runningTasks = state.persistedTasks.filter((t) => t.status === 'running');
  const hasRunningTask = runningTasks.length > 0;
  const firstProjectId = state.projects[0]?.id ?? '';

  const totalCreditsSpent = state.departmentCredits.reduce(
    (sum, d) => sum + d.consumedCredits,
    0
  );
  const totalSkills = state.skillsSummary?.totalSkills ?? state.skills.length;

  return (
    <div className="space-y-4">
      <MetricStrip
        ariaLabel="Executive Control Center telemetry"
        items={[
          {
            id: 'metric-active-runs',
            label: 'Persisted Running Tasks',
            value: runningTasks.length,
            detail: hasRunningTask
              ? 'Red border & links active (real backend task)'
              : 'No running tasks — red off',
          },
          {
            id: 'metric-projects',
            label: 'Governed Projects',
            value: state.projects.length,
            detail:
              state.projects.length === 0
                ? 'No projects yet'
                : `${state.projects.filter((p) => p.overallStatus === 'active_pilot').length} active pilot`,
          },
          {
            id: 'metric-charter',
            label: 'CEO Operational Charter',
            value: state.ceoCharter
              ? state.ceoCharter.status === 'active'
                ? 'ACTIVE'
                : 'REVOKED'
              : 'NONE',
            detail: state.ceoCharter?.termExpiresAt
              ? `Term expires ${state.ceoCharter.termExpiresAt.slice(0, 10)}`
              : 'No charter issued yet',
          },
          {
            id: 'metric-skills',
            label: 'Company Brain Skills',
            value: totalSkills,
            detail: state.skillsSummary
              ? `${state.skillsSummary.domainCount} domains`
              : 'No skills loaded',
          },
          {
            id: 'metric-credits',
            label: 'Virtual Credits Consumed',
            value: <VirtualCreditTag credits={totalCreditsSpent} compact />,
            detail: `Ceiling: ${state.creditCeiling.toLocaleString()} VC (not money)`,
          },
        ]}
      />

      <SurfacePanel
        id="panel-company-brain"
        title="Interactive 3D Company Brain"
        subtitle="Founder → CEO → Board Seats → Dept Heads → Managers → Employees → Projects. Red illumination strictly reflects real persisted running tasks from GET /projects/tasks."
        activePersistedRun={hasRunningTask}
        actions={
          <Button
            size="sm"
            variant="secondary"
            disabled={!state.backendOnline || !firstProjectId}
            onClick={() => {
              if (firstProjectId) {
                void advanceProjectStep(firstProjectId);
              }
            }}
          >
            Run Bounded Safe Step
          </Button>
        }
      >
        <CompanyBrain3D />
      </SurfacePanel>

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-persisted-tasks"
          title="Persisted Tasks (GET /projects/tasks)"
          subtitle="Live task status records returned by the backend API."
        >
          {state.persistedTasks.length === 0 ? (
            <p className="text-xs py-4" style={{ color: 'var(--ago-subtle)' }}>
              No tasks yet
            </p>
          ) : (
            <DataTable
              caption="Persisted backend tasks"
              getRowKey={(t) => t.taskId}
              rows={state.persistedTasks.slice(0, 12)}
              columns={[
                {
                  key: 'title',
                  header: 'Task',
                  render: (t) => (
                    <div>
                      <span className="font-medium">{t.title || t.taskId}</span>
                      <div className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                        {t.taskId}
                      </div>
                    </div>
                  ),
                },
                {
                  key: 'project',
                  header: 'Project',
                  render: (t) => t.projectTitle || t.projectId || '—',
                },
                {
                  key: 'status',
                  header: 'Status',
                  render: (t) => (
                    <Badge
                      tone={
                        t.status === 'running'
                          ? 'danger'
                          : t.status === 'completed'
                            ? 'success'
                            : t.status === 'failed'
                              ? 'warning'
                              : 'neutral'
                      }
                    >
                      {t.status}
                    </Badge>
                  ),
                },
              ]}
            />
          )}
        </SurfacePanel>

        <SurfacePanel
          id="panel-employee-states"
          title="Node Execution & Event Counts"
          subtitle="Live hierarchy nodes from /org-os/hierarchy and /workforce/employees."
        >
          {state.nodes.length === 0 ? (
            <p className="text-xs py-4" style={{ color: 'var(--ago-subtle)' }}>
              No employees or hierarchy nodes yet
            </p>
          ) : (
            <DataTable
              caption="Organization nodes execution states and event counts"
              getRowKey={(n) => n.id}
              rows={state.nodes.slice(0, 10)}
              onRowSelect={(n) => openEmployeeEventModal(n.id)}
              columns={[
                {
                  key: 'name',
                  header: 'Node',
                  render: (n) => (
                    <div>
                      <span className="font-semibold">{n.codeName}</span>
                      <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                        {n.roleTitle}
                      </div>
                    </div>
                  ),
                },
                {
                  key: 'state',
                  header: 'State',
                  render: (n) => <ExecutionStateBadge state={n.executionState} compact />,
                },
                {
                  key: 'project',
                  header: 'Active Project',
                  render: (n) => n.activeProjectTitle ?? '—',
                },
                {
                  key: 'counts',
                  header: 'Life / Unread',
                  mono: true,
                  align: 'right',
                  render: (n) => {
                    const unread = Math.max(0, n.lifetimeEventCount - n.lastReadEventSeq);
                    return (
                      <span>
                        {n.lifetimeEventCount} /{' '}
                        <strong style={{ color: unread > 0 ? 'var(--ago-accent)' : undefined }}>
                          {unread}
                        </strong>
                      </span>
                    );
                  },
                },
              ]}
            />
          )}
        </SurfacePanel>
      </div>
    </div>
  );
}
