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
import { useAgoStore } from '@/lib/ago-store';

export function ModelsSandboxView() {
  const { state, configureProviderConnector } = useAgoStore();
  const [selectedProviderId, setSelectedProviderId] = useState(
    state.modelProviders[1]?.id ?? state.modelProviders[0]?.id ?? ''
  );
  const [keyInput, setKeyInput] = useState('');
  const [monthlyLimit, setMonthlyLimit] = useState('500');

  const handleSaveConnector = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProviderId) return;
    void configureProviderConnector(
      selectedProviderId,
      keyInput,
      Number(monthlyLimit) || 100
    );
    setKeyInput('');
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-3">
        <SurfacePanel
          id="panel-model-providers"
          title="AI Model Provider Connectors"
          subtitle="Local Ollama verified; external cloud keys stored only as masked vault metadata."
          className="lg:col-span-2"
        >
          <DataTable
            caption="AI model providers"
            getRowKey={(p) => p.id}
            rows={state.modelProviders}
            selectedRowKey={selectedProviderId}
            onRowSelect={(p) => {
              setSelectedProviderId(p.id);
              setMonthlyLimit(String(p.monthlyCallLimit));
            }}
            columns={[
              {
                key: 'provider',
                header: 'Provider',
                render: (p) => (
                  <div>
                    <span className="font-semibold">{p.providerName}</span>
                    <div className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                      {p.models.join(', ')}
                    </div>
                  </div>
                ),
              },
              {
                key: 'status',
                header: 'Status',
                render: (p) =>
                  p.status === 'verified_local' ? (
                    <Badge tone="success">Verified Local</Badge>
                  ) : p.status === 'configured_unproved_live' ? (
                    <VerificationBadge
                      status="partial"
                      customLabel="Configured (Unproved Live)"
                    />
                  ) : (
                    <VerificationBadge status="not_verified" customLabel="Not Configured" />
                  ),
              },
              {
                key: 'quota',
                header: 'Monthly Cap',
                mono: true,
                render: (p) => `${p.monthlyCallsUsed}/${p.monthlyCallLimit} calls`,
              },
              {
                key: 'fallback',
                header: 'Fallback',
                render: (p) => (
                  <Badge tone="neutral">
                    {p.fallbackToOllama ? 'Ollama Fallback' : 'None'}
                  </Badge>
                ),
              },
            ]}
          />
        </SurfacePanel>

        <SurfacePanel
          id="panel-configure-provider"
          title="Configure Provider Vault"
          subtitle="API keys are masked and never sent to company chat or logs."
        >
          <form onSubmit={handleSaveConnector} className="space-y-3">
            <div>
              <label htmlFor="prov-select" className="ago-label">
                Provider
              </label>
              <select
                id="prov-select"
                className="ago-select"
                value={selectedProviderId}
                onChange={(e) => setSelectedProviderId(e.target.value)}
              >
                {state.modelProviders.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.providerName}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="prov-key" className="ago-label">
                Vault Key Token (stored masked)
              </label>
              <input
                id="prov-key"
                type="password"
                className="ago-input ago-mono"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder="sk-... (never echoed)"
                autoComplete="off"
              />
            </div>
            <div>
              <label htmlFor="prov-limit" className="ago-label">
                Monthly Call Ceiling
              </label>
              <input
                id="prov-limit"
                type="number"
                min={1}
                className="ago-input ago-mono"
                value={monthlyLimit}
                onChange={(e) => setMonthlyLimit(e.target.value)}
              />
            </div>
            <Button type="submit" variant="primary" size="sm">
              Save Connector Policy
            </Button>
          </form>
        </SurfacePanel>
      </div>

      <SurfacePanel
        id="panel-model-routing"
        title="Workforce Manager Model Routing Decisions"
        subtitle="Audit trail showing why each task selected a specific provider/model under monthly limits."
      >
        <DataTable
          caption="Model routing decisions"
          getRowKey={(d) => d.id}
          rows={state.modelDecisions}
          columns={[
            {
              key: 'task',
              header: 'Task / Role',
              render: (d) => (
                <div>
                  <span className="font-semibold">{d.taskKind}</span>
                  <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {d.roleName}
                  </div>
                </div>
              ),
            },
            {
              key: 'model',
              header: 'Chosen Model',
              mono: true,
              render: (d) => `${d.chosenProvider} / ${d.chosenModel}`,
            },
            { key: 'rationale', header: 'Rationale', render: (d) => <span className="text-xs">{d.rationale}</span> },
            {
              key: 'credits',
              header: 'Cost',
              align: 'right',
              render: (d) => <VirtualCreditTag credits={d.virtualCreditsSpent} compact />,
            },
          ]}
        />
      </SurfacePanel>

      <SurfacePanel
        id="panel-docker-qa"
        title="Docker QA Sandbox Receipts (Isolated · Non-Root · Immutable Tests)"
        subtitle="Candidates execute in isolated Docker sandboxes with immutable original tests and independent AI QA verdicts."
      >
        <DataTable
          caption="Docker QA sandbox receipts"
          getRowKey={(r) => r.receiptId}
          rows={state.qaReceipts}
          columns={[
            {
              key: 'receipt',
              header: 'Receipt / Project',
              render: (r) => (
                <div>
                  <span className="ago-mono font-semibold text-xs">{r.receiptId}</span>
                  <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {r.projectTitle} · {r.stageOrModule}
                  </div>
                </div>
              ),
            },
            {
              key: 'sandbox',
              header: 'Container Policy',
              mono: true,
              render: (r) => (
                <div>
                  <div className="text-xs">{r.image}</div>
                  <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    {r.containerFlags}
                  </div>
                </div>
              ),
            },
            {
              key: 'outcome',
              header: 'Docker Outcome',
              render: (r) => (
                <Badge tone={r.outcome === 'PASS' ? 'success' : 'danger'}>
                  {r.outcome} ({r.testCasesRun} tests)
                </Badge>
              ),
            },
            {
              key: 'aiqa',
              header: 'Independent AI QA',
              render: (r) => (
                <div>
                  <Badge tone={r.independentAiQaVerdict === 'PASS' ? 'success' : 'danger'}>
                    {r.independentAiQaVerdict}
                  </Badge>
                  <div className="ago-mono text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
                    Tests immutable: {r.originalTestsImmutable ? 'YES' : 'NO'}
                  </div>
                </div>
              ),
            },
          ]}
        />
      </SurfacePanel>
    </div>
  );
}
