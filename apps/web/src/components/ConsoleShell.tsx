'use client';

import React, { useEffect, useState } from 'react';
import { Badge, Button } from '@ago/ui';
import {
  Activity,
  Brain,
  Cpu,
  FolderKanban,
  Gavel,
  Menu,
  MessageSquare,
  Moon,
  RefreshCw,
  RotateCcw,
  Sun,
  TrendingUp,
  Users,
  X,
} from 'lucide-react';
import { useAgoStore } from '@/lib/ago-store';
import type { PrincipalRoleView } from '@/lib/types';
import { EmployeeEventModal } from './EmployeeEventModal';
import { BrainSkillsView } from './views/BrainSkillsView';
import { BoardGovernanceView } from './views/BoardGovernanceView';
import { CommsPlatformView } from './views/CommsPlatformView';
import { ControlCenterView } from './views/ControlCenterView';
import { EconomicsTwinCalendarView } from './views/EconomicsTwinCalendarView';
import { ModelsSandboxView } from './views/ModelsSandboxView';
import { ProjectsView } from './views/ProjectsView';
import { WorkforceView } from './views/WorkforceView';

type WorkspaceId =
  | 'control-center'
  | 'projects'
  | 'board'
  | 'workforce'
  | 'brain'
  | 'models'
  | 'economics'
  | 'comms';

interface NavItem {
  id: WorkspaceId;
  label: string;
  shortLabel: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}

const WORKSPACES: NavItem[] = [
  {
    id: 'control-center',
    label: '1. Control Center & 3D Brain',
    shortLabel: 'Control Center',
    description: 'Interactive 3D Company Brain, active persisted task states, and runner logs.',
    icon: Activity,
  },
  {
    id: 'projects',
    label: '2. Projects & Pipeline',
    shortLabel: 'Projects',
    description: 'Portfolio, 9-step Prototype+Integration pipeline, and honest Not verified states (GIT-007).',
    icon: FolderKanban,
  },
  {
    id: 'board',
    label: '3. Board & Governance',
    shortLabel: 'Board',
    description: '5-seat debate, veto/override, immutable Constitution/DNA, and CEO charter revoke.',
    icon: Gavel,
  },
  {
    id: 'workforce',
    label: '4. Workforce & Hierarchy',
    shortLabel: 'Workforce',
    description: 'ORG-016 approval queue, MGR-001..004 history, and isolated Founder Assistant.',
    icon: Users,
  },
  {
    id: 'brain',
    label: '5. Brain Skills & Memory',
    shortLabel: 'Brain & Skills',
    description: '21 canonical domains, skill gaps, scoped memories, and Knowledge Graph.',
    icon: Brain,
  },
  {
    id: 'models',
    label: '6. AI Models & Sandbox',
    shortLabel: 'Models & QA',
    description: 'Model providers, Workforce Manager routing, and isolated Docker QA receipts.',
    icon: Cpu,
  },
  {
    id: 'economics',
    label: '7. Economics, Twin & Calendar',
    shortLabel: 'Economics',
    description: 'Virtual credits (not money), Digital Twin what-if simulator, and Org Calendar.',
    icon: TrendingUp,
  },
  {
    id: 'comms',
    label: '8. Chat, Reports & API',
    shortLabel: 'Comms & API',
    description: 'Company Chat vs Private Manager Reports, Marketplace assets, and API contracts.',
    icon: MessageSquare,
  },
];

export function ConsoleShell() {
  const {
    state,
    theme,
    setTheme,
    principalView,
    setPrincipalView,
    actionBanner,
    refreshTelemetry,
    clearLocalDrafts,
  } = useAgoStore();

  const [activeWorkspace, setActiveWorkspace] = useState<WorkspaceId>('control-center');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Ensure horizontally scrollable DataTable wrappers are keyboard-focusable (WCAG 2.1 AA)
  useEffect(() => {
    const main = document.getElementById('main-content');
    if (!main) return;
    main.querySelectorAll<HTMLElement>('.ago-table-wrapper').forEach((wrapper) => {
      if (!wrapper.hasAttribute('tabindex')) {
        wrapper.setAttribute('tabindex', '0');
      }
      if (!wrapper.hasAttribute('role')) {
        wrapper.setAttribute('role', 'region');
      }
      if (!wrapper.hasAttribute('aria-label')) {
        const caption = wrapper.querySelector('caption')?.textContent?.trim();
        wrapper.setAttribute('aria-label', caption || 'Scrollable data table');
      }
    });
  }, [activeWorkspace]);

  const activeNav =
    WORKSPACES.find((w) => w.id === activeWorkspace) ?? WORKSPACES[0]!;

  const renderWorkspace = () => {
    switch (activeWorkspace) {
      case 'control-center':
        return <ControlCenterView />;
      case 'projects':
        return <ProjectsView />;
      case 'board':
        return <BoardGovernanceView />;
      case 'workforce':
        return <WorkforceView />;
      case 'brain':
        return <BrainSkillsView />;
      case 'models':
        return <ModelsSandboxView />;
      case 'economics':
        return <EconomicsTwinCalendarView />;
      case 'comms':
        return <CommsPlatformView />;
    }
  };

  return (
    <div className="min-h-screen flex flex-col lg:flex-row">
      {/* Desktop Sidebar Navigation */}
      <aside
        aria-label="AGO Console Workspaces"
        className="hidden lg:flex lg:w-64 lg:flex-col lg:shrink-0 border-r"
        style={{
          borderColor: 'var(--ago-border)',
          backgroundColor: 'var(--ago-surface)',
        }}
      >
        <div
          className="px-4 py-4 border-b"
          style={{ borderColor: 'var(--ago-border)' }}
        >
          <div className="text-sm font-bold tracking-tight">AGO Executive Console</div>
          <div className="text-[11px]" style={{ color: 'var(--ago-subtle)' }}>
            Autonomous Governed Organization
          </div>
        </div>

        <nav className="flex-1 p-2.5 space-y-1">
          {WORKSPACES.map((item) => {
            const Icon = item.icon;
            const active = item.id === activeWorkspace;
            return (
              <button
                key={item.id}
                type="button"
                aria-current={active ? 'page' : undefined}
                onClick={() => setActiveWorkspace(item.id)}
                className="w-full flex items-center gap-2.5 rounded-md px-3 py-2 text-left text-xs font-medium transition-colors"
                style={{
                  backgroundColor: active ? 'var(--ago-accent-soft)' : 'transparent',
                  color: active ? 'var(--ago-ink)' : 'var(--ago-muted)',
                  border: active
                    ? '1px solid var(--ago-accent)'
                    : '1px solid transparent',
                }}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div
          className="p-3 border-t text-[11px] space-y-1.5"
          style={{ borderColor: 'var(--ago-border)', color: 'var(--ago-subtle)' }}
        >
          <div>
            Mode:{' '}
            <Badge
              tone={state.backendOnline ? 'success' : 'danger'}
            >
              {state.backendOnline ? 'Live Backend' : 'Backend offline'}
            </Badge>
          </div>
          <div className="ago-mono">
            Synced:{' '}
            {state.lastSyncedAt
              ? new Date(state.lastSyncedAt).toLocaleTimeString()
              : 'Never'}
          </div>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden flex"
          style={{ backgroundColor: 'rgba(6, 9, 14, 0.7)' }}
          onClick={() => setMobileMenuOpen(false)}
        >
          <aside
            aria-label="Mobile workspace navigation"
            className="w-72 max-w-[85vw] h-full border-r p-3 flex flex-col"
            style={{
              borderColor: 'var(--ago-border)',
              backgroundColor: 'var(--ago-surface)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between pb-3 border-b" style={{ borderColor: 'var(--ago-border)' }}>
              <span className="text-sm font-bold">AGO Workspaces</span>
              <button
                type="button"
                aria-label="Close navigation menu"
                className="ago-btn ago-btn-ghost ago-btn-sm"
                onClick={() => setMobileMenuOpen(false)}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <nav className="mt-2 space-y-1 flex-1 overflow-y-auto">
              {WORKSPACES.map((item) => {
                const Icon = item.icon;
                const active = item.id === activeWorkspace;
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-current={active ? 'page' : undefined}
                    onClick={() => {
                      setActiveWorkspace(item.id);
                      setMobileMenuOpen(false);
                    }}
                    className="w-full flex items-center gap-2.5 rounded-md px-3 py-2 text-left text-xs font-medium"
                    style={{
                      backgroundColor: active ? 'var(--ago-accent-soft)' : 'transparent',
                      color: active ? 'var(--ago-ink)' : 'var(--ago-muted)',
                      border: active
                        ? '1px solid var(--ago-accent)'
                        : '1px solid transparent',
                    }}
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </nav>
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        <header
          className="sticky top-0 z-30 border-b px-4 py-3 flex flex-wrap items-center justify-between gap-2"
          style={{
            borderColor: 'var(--ago-border)',
            backgroundColor: 'var(--ago-surface)',
          }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              aria-label="Open navigation menu"
              className="lg:hidden ago-btn ago-btn-secondary ago-btn-sm"
              onClick={() => setMobileMenuOpen(true)}
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="min-w-0">
              <h1 className="text-base font-bold tracking-tight truncate">
                {activeNav.label}
              </h1>
              <p className="text-xs truncate" style={{ color: 'var(--ago-muted)' }}>
                {activeNav.description}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="principal-view-select" className="sr-only">
              Principal role view
            </label>
            <select
              id="principal-view-select"
              className="ago-select w-auto text-xs py-1.5"
              value={principalView}
              onChange={(e) => setPrincipalView(e.target.value as PrincipalRoleView)}
            >
              <option value="founder">View: Founder</option>
              <option value="department_head">View: Dept Head</option>
              <option value="employee">View: Employee</option>
            </select>

            <Button
              size="sm"
              variant="secondary"
              aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
              leftIcon={
                theme === 'dark' ? (
                  <Sun className="h-3.5 w-3.5" />
                ) : (
                  <Moon className="h-3.5 w-3.5" />
                )
              }
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
            >
              {theme === 'dark' ? 'Light' : 'Dark'}
            </Button>

            <Button
              size="sm"
              variant="secondary"
              leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
              onClick={() => void refreshTelemetry()}
            >
              Refresh
            </Button>

            <Button
              size="sm"
              variant="ghost"
              leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
              onClick={clearLocalDrafts}
            >
              Clear Drafts
            </Button>
          </div>
        </header>

        {!state.backendOnline && (
          <div
            role="alert"
            data-testid="backend-offline-banner"
            className="mx-4 mt-3 rounded-md border px-3 py-2 text-xs font-medium"
            style={{
              borderColor: 'var(--ago-running)',
              backgroundColor: 'var(--ago-running-soft)',
              color: 'var(--ago-ink)',
            }}
          >
            Backend offline — unable to reach live FastAPI server. Showing empty state (no fake fallback data).
          </div>
        )}

        {actionBanner && (
          <div
            role="status"
            aria-live="polite"
            className="mx-4 mt-3 rounded-md border px-3 py-2 text-xs"
            style={{
              borderColor: 'var(--ago-accent)',
              backgroundColor: 'var(--ago-accent-soft)',
            }}
          >
            {actionBanner}
          </div>
        )}

        <main id="main-content" tabIndex={-1} className="flex-1 p-4 space-y-4">
          {renderWorkspace()}
        </main>
      </div>

      <EmployeeEventModal />
    </div>
  );
}
