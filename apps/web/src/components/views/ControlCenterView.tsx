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
import { Play, Square } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';
import { CompanyBrain3D } from '../CompanyBrain3D';

export function ControlCenterView() {
  const {
    state,
    togglePersistedTaskExecution,
    advanceProjectStep,
    openEmployeeEventModal,
  } = useAgoStore();

  const forge = state.nodes.find((n) => n.id === 'node-emp-forge');
  const isForgeRunning =
    forge?.persistedRun !== null && forge?.persistedRun?.status === 'running';

  const totalCreditsSpent = state.departmentCredits.reduce(
    (sum, d) => sum + d.consumedCredits,
    0
  );
  const runningNodes = state.nodes.filter(
    (n) => n.persistedRun?.status === 'running'
  ).length;
  const unreadTotal = state.nodes.reduce(
    (sum, n) => sum + Math.max(0, n.lifetimeEventCount - n.lastReadEventSeq),
    0
  );

  return (
    <div className="space-y-4">
      <MetricStrip
        ariaLabel="Executive Control Center telemetry"
        items={[
          {
            id: 'metric-active-runs',
            label: 'Persisted Running Tasks',
            value: runningNodes,
            detail:
              runningNodes > 0
                ? 'Red border & links active (VIS-002)'
                : 'No persisted active run — red off',
          },
          {
            id: 'metric-projects',
            label: 'Governed Projects',
            value: state.projects.length,
            detail: `${state.projects.filter((p) => p.overallStatus === 'active_pilot').length} active pilot`,
          },
          {
            id: 'metric-charter',
            label: 'CEO Operational Charter',
            value:
              state.ceoCharter.status === 'active' ? 'ACTIVE' : 'REVOKED',
            detail: `Term expires ${state.ceoCharter.termExpiresAt.slice(0, 10)}`,
          },
          {
            id: 'metric-credits',
            label: 'Virtual Credits Consumed',
            value: <VirtualCreditTag credits={totalCreditsSpent} compact />,
            detail: `Ceiling: ${state.creditCeiling.toLocaleString()} VC (not money)`,
          },
          {
            id: 'metric-events',
            label: 'Unread Employee Events',
            value: unreadTotal,
            detail: 'Durable lifetime counts preserved',
          },
        ]}
      />

      <SurfacePanel
        id="panel-company-brain"
        title="Interactive 3D Company Brain"
        subtitle="Founder → CEO → Board Seats → Dept Heads → Managers → Employees → Projects. Red illumination strictly reflects persisted running tasks."
        activePersistedRun={isForgeRunning}
        actions={
          <>
            <Button
              size="sm"
              variant={isForgeRunning ? 'danger' : 'primary'}
              leftIcon={
                isForgeRunning ? (
                  <Square className="h-3.5 w-3.5" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )
              }
              onClick={() => {
                void togglePersistedTaskExecution();
              }}
            >
              {isForgeRunning
                ? 'Complete Persisted Run'
                : 'Start Persisted Run'}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                void advanceProjectStep('proj-admissionflow');
              }}
            >
              Run Bounded Safe Step
            </Button>
          </>
        }
      >
        <CompanyBrain3D />
      </SurfacePanel>

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-runner-logs"
          title="Bounded Advance Runner Log"
          subtitle="Audited execution transitions with immutable receipt references."
        >
          <DataTable
            caption="Bounded advance runner log entries"
            getRowKey={(r) => r.id}
            rows={state.runnerLogs.slice(0, 8)}
            columns={[
              {
                key: 'actor',
                header: 'Actor',
                render: (r) => <span className="font-medium">{r.actor}</span>,
              },
              {
                key: 'stepType',
                header: 'Step',
                render: (r) => (
                  <Badge
                    tone={
                      r.stepType === 'founder_stop'
                        ? 'danger'
                        : r.stepType === 'docker_qa'
                        ? 'success'
                        : 'info'
                    }
                  >
                    {r.stepType}
                  </Badge>
                ),
              },
              {
                key: 'message',
                header: 'Detail',
                render: (r) => (
                  <div>
                    <p className="text-xs leading-snug">{r.message}</p>
                    <p className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      {r.receiptId}
                    </p>
                  </div>
                ),
              },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-employee-states"
          title="Node Execution & Event Counts"
          subtitle="Click any row to open its durable counted event popup (lifetime vs unread)."
        >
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
        </SurfacePanel>
      </div>
    </div>
  );
}
