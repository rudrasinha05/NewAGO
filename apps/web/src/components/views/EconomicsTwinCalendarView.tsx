'use client';

import React, { useMemo, useState } from 'react';
import {
  Badge,
  Button,
  DataTable,
  MetricStrip,
  SurfacePanel,
  VirtualCreditTag,
} from '@ago/ui';
import { CalendarPlus } from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';
import type { DigitalTwinScenarioResult, OrgCalendarEvent } from '@/lib/types';

export function EconomicsTwinCalendarView() {
  const { state, addCalendarEvent } = useAgoStore();

  // Digital Twin what-if simulator (strictly local preview, appliedToProduction: false)
  const [staffingDelta, setStaffingDelta] = useState(1);
  const [capDeltaPct, setCapDeltaPct] = useState(10);
  const [concurrentProjects, setConcurrentProjects] = useState(2);

  // Calendar event creation form
  const [calTitle, setCalTitle] = useState('');
  const [calWindow, setCalWindow] = useState('Sat 02:00–04:00 UTC');
  const [calCategory, setCalCategory] =
    useState<OrgCalendarEvent['category']>('maintenance_window');
  const [calRule, setCalRule] = useState('Pause non-P0 runs during window.');

  const totalAllocated = state.departmentCredits.reduce(
    (s, d) => s + d.allocatedCredits,
    0
  );
  const totalConsumed = state.departmentCredits.reduce(
    (s, d) => s + d.consumedCredits,
    0
  );

  const twinResult: DigitalTwinScenarioResult = useMemo(() => {
    const baseCredits = Math.max(200, totalConsumed);
    const projectedVirtualCredits = Math.round(
      baseCredits * (1 + capDeltaPct / 100) * (concurrentProjects / 2) * (1 + staffingDelta * 0.12)
    );
    const scheduleRiskPct = Math.max(
      8,
      Math.min(92, Math.round(32 + concurrentProjects * 14 - staffingDelta * 9))
    );
    return {
      scenarioName: `What-If: ${staffingDelta >= 0 ? `+${staffingDelta}` : staffingDelta} staff, ${concurrentProjects} concurrent projects`,
      staffingDelta,
      monthlyModelCapDeltaPct: capDeltaPct,
      concurrentProjects,
      projectedVirtualCredits,
      scheduleRiskPct,
      bottleneckStage:
        concurrentProjects >= 3 ? 'Docker QA & Integration Gate' : 'Module Development',
      uncertaintyBand: `±${Math.max(10, Math.round(12 + concurrentProjects * 4))}%`,
      appliedToProduction: false,
    };
  }, [capDeltaPct, concurrentProjects, staffingDelta, totalConsumed]);

  const handleAddEvent = (e: React.FormEvent) => {
    e.preventDefault();
    if (!calTitle.trim()) return;
    void addCalendarEvent({
      title: calTitle.trim(),
      category: calCategory,
      windowLabel: calWindow.trim() || 'TBD Window',
      visibility: 'tenant_visible',
      governanceRule: calRule.trim() || 'Standard governance policy.',
    });
    setCalTitle('');
  };

  return (
    <div className="space-y-4">
      <MetricStrip
        ariaLabel="Virtual credits and economics telemetry"
        items={[
          {
            id: 'econ-allocated',
            label: 'Allocated Virtual Credits',
            value: <VirtualCreditTag credits={totalAllocated} compact />,
            detail: 'Internal compute budget · NOT money (BUS-001)',
          },
          {
            id: 'econ-consumed',
            label: 'Consumed Virtual Credits',
            value: <VirtualCreditTag credits={totalConsumed} compact />,
            detail: `${Math.round((totalConsumed / Math.max(1, totalAllocated)) * 100)}% of department allocation`,
          },
          {
            id: 'econ-ceiling',
            label: 'Organization Ceiling',
            value: <VirtualCreditTag credits={state.creditCeiling} compact />,
            detail: 'Hard ceiling enforced before paid inference',
          },
          {
            id: 'econ-income',
            label: 'Verified Real Revenue',
            value: `$${state.projects.reduce((s, p) => s + p.verifiedCommercialIncomeUsd, 0)}`,
            detail: 'Strict customer receipt requirement',
          },
        ]}
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <SurfacePanel
          id="panel-dept-credits"
          title="Department Virtual Credit Allocation (Internal Units · Not Money)"
          subtitle="Tracks internal AI compute usage separately from real USD commercial revenue."
        >
          <DataTable
            caption="Department virtual credit allocation"
            getRowKey={(d) => d.department}
            rows={state.departmentCredits}
            columns={[
              { key: 'dept', header: 'Department', render: (d) => <span className="font-semibold">{d.department}</span> },
              {
                key: 'alloc',
                header: 'Allocated',
                align: 'right',
                render: (d) => <VirtualCreditTag credits={d.allocatedCredits} compact />,
              },
              {
                key: 'used',
                header: 'Consumed',
                align: 'right',
                render: (d) => <VirtualCreditTag credits={d.consumedCredits} compact />,
              },
              { key: 'workers', header: 'Active', align: 'right', mono: true, render: (d) => d.activeWorkers },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-digital-twin"
          title="Digital Twin What-If Simulator (Sandbox Only)"
          subtitle="Non-destructive scenario preview. Never modifies production state (appliedToProduction: false)."
        >
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="twin-staff" className="ago-label">
                  Staffing Delta ({staffingDelta >= 0 ? `+${staffingDelta}` : staffingDelta})
                </label>
                <input
                  id="twin-staff"
                  type="range"
                  min={-2}
                  max={5}
                  value={staffingDelta}
                  onChange={(e) => setStaffingDelta(Number(e.target.value))}
                  className="w-full"
                />
              </div>
              <div>
                <label htmlFor="twin-cap" className="ago-label">
                  Model Cap Delta ({capDeltaPct}%)
                </label>
                <input
                  id="twin-cap"
                  type="range"
                  min={-30}
                  max={80}
                  step={5}
                  value={capDeltaPct}
                  onChange={(e) => setCapDeltaPct(Number(e.target.value))}
                  className="w-full"
                />
              </div>
              <div>
                <label htmlFor="twin-proj" className="ago-label">
                  Concurrent Projects ({concurrentProjects})
                </label>
                <input
                  id="twin-proj"
                  type="range"
                  min={1}
                  max={5}
                  value={concurrentProjects}
                  onChange={(e) => setConcurrentProjects(Number(e.target.value))}
                  className="w-full"
                />
              </div>
            </div>

            <div
              className="rounded-md border p-3 text-xs space-y-2"
              style={{ borderColor: 'var(--ago-border)', backgroundColor: 'var(--ago-elevated)' }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">{twinResult.scenarioName}</span>
                <Badge tone="info">Simulation Only · Not Applied</Badge>
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                <div>
                  <span style={{ color: 'var(--ago-muted)' }}>Projected Compute:</span>{' '}
                  <strong className="ago-mono">{twinResult.projectedVirtualCredits} VC</strong>
                </div>
                <div>
                  <span style={{ color: 'var(--ago-muted)' }}>Schedule Risk:</span>{' '}
                  <strong className="ago-mono">{twinResult.scheduleRiskPct}%</strong>
                </div>
                <div>
                  <span style={{ color: 'var(--ago-muted)' }}>Uncertainty:</span>{' '}
                  <strong className="ago-mono">{twinResult.uncertaintyBand}</strong>
                </div>
              </div>
              <div style={{ color: 'var(--ago-subtle)' }}>
                Primary Bottleneck: {twinResult.bottleneckStage}
              </div>
            </div>
          </div>
        </SurfacePanel>
      </div>

      <SurfacePanel
        id="panel-market-signals"
        title="Market Opportunity Signals"
        subtitle="Hypotheses remain unvalidated until backed by real verified customer receipts."
      >
        <DataTable
          caption="Market opportunity signals"
          getRowKey={(m) => m.id}
          rows={state.marketSignals}
          columns={[
            { key: 'venture', header: 'Project / Venture', render: (m) => <span className="font-semibold">{m.projectOrVenture}</span> },
            { key: 'thesis', header: 'Thesis', render: (m) => <span className="text-xs">{m.thesis}</span> },
            {
              key: 'class',
              header: 'Evidence',
              render: (m) => (
                <Badge tone={m.classification === 'EVIDENCE_VALIDATED' ? 'success' : 'warning'}>
                  {m.classification}
                </Badge>
              ),
            },
            {
              key: 'receipts',
              header: 'Verified USD',
              mono: true,
              align: 'right',
              render: (m) => `$${m.verifiedCustomerReceiptsUsd}`,
            },
          ]}
        />
      </SurfacePanel>

      <div className="grid gap-4 lg:grid-cols-3">
        <SurfacePanel
          id="panel-org-calendar"
          title="Organizational Calendar (S30)"
          subtitle="Release freezes, maintenance windows, quiet hours, and simulation schedules."
          className="lg:col-span-2"
        >
          <DataTable
            caption="Organizational calendar events"
            getRowKey={(e) => e.id}
            rows={state.calendarEvents}
            columns={[
              { key: 'title', header: 'Window', render: (e) => <span className="font-semibold">{e.title}</span> },
              { key: 'cat', header: 'Category', render: (e) => <Badge tone="info">{e.category.replace('_', ' ')}</Badge> },
              { key: 'time', header: 'Schedule', mono: true, render: (e) => e.windowLabel },
              { key: 'rule', header: 'Governance Rule', render: (e) => <span className="text-xs">{e.governanceRule}</span> },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-add-calendar"
          title="Schedule Governance Window"
        >
          <form onSubmit={handleAddEvent} className="space-y-3">
            <div>
              <label htmlFor="cal-title" className="ago-label">
                Event Title
              </label>
              <input
                id="cal-title"
                className="ago-input"
                value={calTitle}
                onChange={(e) => setCalTitle(e.target.value)}
                placeholder="e.g., Q1 Release Freeze"
                required
              />
            </div>
            <div>
              <label htmlFor="cal-category" className="ago-label">
                Category
              </label>
              <select
                id="cal-category"
                className="ago-select"
                value={calCategory}
                onChange={(e) =>
                  setCalCategory(e.target.value as OrgCalendarEvent['category'])
                }
              >
                <option value="sprint_cycle">Sprint Cycle</option>
                <option value="release_freeze">Release Freeze</option>
                <option value="maintenance_window">Maintenance Window</option>
                <option value="simulation_learning">Simulation / Learning</option>
                <option value="quiet_hours">Quiet Hours</option>
              </select>
            </div>
            <div>
              <label htmlFor="cal-window" className="ago-label">
                Time Window
              </label>
              <input
                id="cal-window"
                className="ago-input ago-mono"
                value={calWindow}
                onChange={(e) => setCalWindow(e.target.value)}
              />
            </div>
            <div>
              <label htmlFor="cal-rule" className="ago-label">
                Governance Rule
              </label>
              <input
                id="cal-rule"
                className="ago-input"
                value={calRule}
                onChange={(e) => setCalRule(e.target.value)}
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              leftIcon={<CalendarPlus className="h-3.5 w-3.5" />}
            >
              Add Calendar Window
            </Button>
          </form>
        </SurfacePanel>
      </div>
    </div>
  );
}
