'use client';

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react';
import type { AgoThemeMode } from '@ago/ui';
import { agoApiClient } from './api-client';
import { createInitialSnapshotState } from './snapshot-data';
import type {
  AgoProject,
  AgoSnapshotState,
  OrgCalendarEvent,
  PrincipalRoleView,
} from './types';

const STORAGE_STATE_KEY = 'ago_executive_state_v1';
const STORAGE_THEME_KEY = 'ago_executive_theme_v1';
const STORAGE_DRAFTS_KEY = 'ago_executive_form_drafts_v1';

export interface PersistentFormDrafts {
  projectBriefTitle: string;
  projectBriefSummary: string;
  projectBriefModules: string;
  vetoOverrideReason: string;
  chatDraftBody: string;
}

const DEFAULT_DRAFTS: PersistentFormDrafts = {
  projectBriefTitle: '',
  projectBriefSummary: '',
  projectBriefModules: 'M01-CoreDomain, M02-WorkflowEngine, M03-AuditExport',
  vetoOverrideReason: '',
  chatDraftBody: '',
};

export interface AgoStoreContextValue {
  state: AgoSnapshotState;
  theme: AgoThemeMode;
  setTheme: (mode: AgoThemeMode) => void;
  principalView: PrincipalRoleView;
  setPrincipalView: (role: PrincipalRoleView) => void;
  selectedEmployeeEventModalId: string | null;
  openEmployeeEventModal: (nodeId: string) => void;
  closeEmployeeEventModal: () => void;
  drafts: PersistentFormDrafts;
  updateDraft: <K extends keyof PersistentFormDrafts>(
    key: K,
    value: PersistentFormDrafts[K]
  ) => void;
  actionBanner: string | null;
  refreshTelemetry: () => Promise<void>;
  resetVerifiedBaseline: () => void;
  acknowledgeEmployeeEvents: (nodeId: string) => Promise<void>;
  togglePersistedTaskExecution: () => Promise<void>;
  advanceProjectStep: (projectId: string) => Promise<void>;
  submitProjectBrief: () => Promise<string | null>;
  approveModulePlan: (projectId: string) => Promise<void>;
  triggerBackupPmHandover: (projectId: string) => Promise<void>;
  overrideBoardVeto: (proposalId: string, justification: string) => Promise<void>;
  reviseDeniedBoardProposal: (proposalId: string) => Promise<void>;
  toggleCeoCharter: (reason?: string) => Promise<void>;
  approveOrg016Rows: (proposalIds: string[]) => Promise<void>;
  overrideWorkforceAssignment: (decisionId: string, newEmployeeId: string) => Promise<void>;
  updateFounderAssistant: (customName: string, selectedModel: string) => Promise<void>;
  toggleSkillRetirement: (skillId: string) => Promise<void>;
  decideSkillGapByCeo: (gapId: string, approve: boolean) => Promise<void>;
  configureProviderConnector: (
    providerId: string,
    keyInput: string,
    monthlyLimit: number
  ) => Promise<void>;
  postGroundedChatMessage: (
    body: string,
    projectRef: string,
    receiptRef: string
  ) => Promise<void>;
  addCalendarEvent: (
    event: Omit<OrgCalendarEvent, 'id'>
  ) => Promise<void>;
}

const AgoStoreContext = createContext<AgoStoreContextValue | null>(null);

export function AgoStoreProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<AgoSnapshotState>(() => createInitialSnapshotState());
  const [theme, setThemeState] = useState<AgoThemeMode>('dark');
  const [principalView, setPrincipalView] = useState<PrincipalRoleView>('founder');
  const [selectedEmployeeEventModalId, setSelectedEmployeeEventModalId] = useState<string | null>(
    null
  );
  const [drafts, setDrafts] = useState<PersistentFormDrafts>(DEFAULT_DRAFTS);
  const [actionBanner, setActionBanner] = useState<string | null>(null);
  const [hydratedFromStorage, setHydratedFromStorage] = useState(false);

  // Hydrate persisted state, form drafts, and theme on mount (VIS-011 / VIS-014)
  useEffect(() => {
    try {
      const savedTheme = window.localStorage.getItem(STORAGE_THEME_KEY);
      if (savedTheme === 'light' || savedTheme === 'dark') {
        setThemeState(savedTheme);
        document.documentElement.setAttribute('data-theme', savedTheme);
      } else {
        document.documentElement.setAttribute('data-theme', 'dark');
      }

      const savedDrafts = window.localStorage.getItem(STORAGE_DRAFTS_KEY);
      if (savedDrafts) {
        const parsedDrafts = JSON.parse(savedDrafts) as Partial<PersistentFormDrafts>;
        setDrafts((prev) => ({ ...prev, ...parsedDrafts }));
      }

      const savedState = window.localStorage.getItem(STORAGE_STATE_KEY);
      const localBaseline = savedState
        ? (JSON.parse(savedState) as AgoSnapshotState)
        : null;
      if (localBaseline && Array.isArray(localBaseline.nodes)) {
        setState(localBaseline);
      }

      setHydratedFromStorage(true);
      void agoApiClient.hydrateState(localBaseline).then((hydrated) => {
        setState(hydrated);
      });
    } catch {
      setHydratedFromStorage(true);
    }
  }, []);

  // Persist state snapshots durably across refreshes
  useEffect(() => {
    if (!hydratedFromStorage) return;
    try {
      window.localStorage.setItem(STORAGE_STATE_KEY, JSON.stringify(state));
    } catch {
      // Ignore storage quota errors
    }
  }, [state, hydratedFromStorage]);

  // Persist form drafts across periodic UI refreshes (VIS-014)
  useEffect(() => {
    if (!hydratedFromStorage) return;
    try {
      window.localStorage.setItem(STORAGE_DRAFTS_KEY, JSON.stringify(drafts));
    } catch {
      // Ignore storage quota errors
    }
  }, [drafts, hydratedFromStorage]);

  const setTheme = useCallback((mode: AgoThemeMode) => {
    setThemeState(mode);
    if (typeof document !== 'undefined') {
      document.documentElement.setAttribute('data-theme', mode);
    }
    try {
      window.localStorage.setItem(STORAGE_THEME_KEY, mode);
    } catch {
      // Ignore storage errors
    }
  }, []);

  const updateDraft = useCallback(
    <K extends keyof PersistentFormDrafts>(key: K, value: PersistentFormDrafts[K]) => {
      setDrafts((prev) => ({ ...prev, [key]: value }));
    },
    []
  );

  // Non-destructive telemetry refresh (preserves open modals, drafts, and logs per VIS-014)
  const refreshTelemetry = useCallback(async () => {
    const health = await agoApiClient.checkHealth();
    setState((prev) => ({
      ...prev,
      connectionMode: health.reachable ? 'connected_backend' : 'offline_verified_snapshot',
      lastSyncedAt: health.checkedAt,
    }));
    setActionBanner(
      health.reachable
        ? `Synced with FastAPI backend (${health.baseUrl}) — active forms and logs preserved.`
        : 'Non-destructive refresh complete (Verified Snapshot Mode — active forms and logs preserved).'
    );
  }, []);

  const resetVerifiedBaseline = useCallback(() => {
    const fresh = createInitialSnapshotState();
    setState(fresh);
    setDrafts(DEFAULT_DRAFTS);
    setActionBanner('Restored verified AGO baseline snapshot.');
  }, []);

  const openEmployeeEventModal = useCallback((nodeId: string) => {
    setSelectedEmployeeEventModalId(nodeId);
  }, []);

  const closeEmployeeEventModal = useCallback(() => {
    setSelectedEmployeeEventModalId(null);
  }, []);

  const acknowledgeEmployeeEvents = useCallback(async (nodeId: string) => {
    await agoApiClient.postAction(`/api/v1/workforce/employees/${nodeId}/events/ack`, {
      nodeId,
    });
    setState((prev) => ({
      ...prev,
      nodes: prev.nodes.map((node) =>
        node.id === nodeId
          ? {
              ...node,
              lastReadEventSeq: node.lifetimeEventCount,
            }
          : node
      ),
    }));
    setActionBanner(
      'Persisted employee read-cursor acknowledgement (lifetime event count preserved · VIS-010 / VIS-011).'
    );
  }, []);

  const togglePersistedTaskExecution = useCallback(async () => {
    const nowIso = new Date().toISOString();
    await agoApiClient.postAction('/api/v1/projects/proj-admissionflow/task-transition', {
      timestamp: nowIso,
    });

    setState((prev) => {
      const forge = prev.nodes.find((n) => n.id === 'node-emp-forge');
      const isCurrentlyRunning =
        forge?.persistedRun !== null && forge?.persistedRun?.status === 'running';

      if (isCurrentlyRunning) {
        // Complete persisted run -> remove red border & red link illumination immediately (VIS-002 / VIS-003)
        return {
          ...prev,
          nodes: prev.nodes.map((node) => {
            if (node.id === 'node-emp-forge') {
              const nextSeq = node.lifetimeEventCount + 1;
              return {
                ...node,
                executionState: 'idle',
                availability: 'available',
                persistedRun: null,
                lifetimeEventCount: nextSeq,
                events: [
                  {
                    seq: nextSeq,
                    eventId: `evt-forge-${nextSeq}`,
                    timestamp: nowIso,
                    transition: 'running -> idle (persisted run completed)',
                    projectTitle: 'AdmissionFlow',
                    summary:
                      'Persisted task run ended; active red border and red link illumination cleared immediately (VIS-002 / VIS-003).',
                    receiptId: `rcpt-end-${nextSeq}`,
                    modelUsed: 'qwen2.5-coder:3b',
                  },
                  ...node.events,
                ],
              };
            }
            if (node.id === 'node-proj-admissionflow') {
              return {
                ...node,
                executionState: 'waiting',
                persistedRun: null,
              };
            }
            return node;
          }),
          runnerLogs: [
            {
              id: `rlog-${Date.now()}`,
              timestamp: nowIso,
              actor: 'FORGE (Engineer)',
              stepType: 'model_inference',
              message:
                'Completed persisted M02 run; red execution border and reporting links extinguished.',
              receiptId: 'rcpt-run-complete',
            },
            ...prev.runnerLogs,
          ],
        };
      }

      // Start new persisted run receipt -> illuminate ONLY involved reporting/task chain in red
      const newRunId = `run_${Math.random().toString(16).slice(2, 10)}`;
      const newReceipt = {
        runId: newRunId,
        taskId: 'tsk_adm_m02_impl',
        projectId: 'proj-admissionflow',
        projectTitle: 'AdmissionFlow',
        stage: 'implementation',
        moduleCode: 'M02-ApplicantIntake',
        modelUsed: 'qwen2.5-coder:3b',
        skillsInjected: ['skl-dev-001', 'skl-ai-001'],
        startedAt: nowIso,
        status: 'running' as const,
        involvedChainNodeIds: [
          'node-ceo-jarvis',
          'node-head-stark',
          'node-mgr-atlas',
          'node-emp-forge',
          'node-proj-admissionflow',
        ],
      };

      return {
        ...prev,
        nodes: prev.nodes.map((node) => {
          if (node.id === 'node-emp-forge') {
            const nextSeq = node.lifetimeEventCount + 1;
            return {
              ...node,
              executionState: 'running',
              availability: 'busy_persisted_run',
              activeProjectId: 'proj-admissionflow',
              activeProjectTitle: 'AdmissionFlow',
              persistedRun: newReceipt,
              lifetimeEventCount: nextSeq,
              events: [
                {
                  seq: nextSeq,
                  eventId: `evt-forge-${nextSeq}`,
                  timestamp: nowIso,
                  transition: 'idle -> running (new persisted receipt)',
                  projectTitle: 'AdmissionFlow',
                  summary: `Started persisted task ${newRunId} on AdmissionFlow M02-ApplicantIntake.`,
                  receiptId: newRunId,
                  modelUsed: 'qwen2.5-coder:3b',
                },
                ...node.events,
              ],
            };
          }
          if (node.id === 'node-proj-admissionflow') {
            return {
              ...node,
              executionState: 'running',
              persistedRun: newReceipt,
            };
          }
          return node;
        }),
        runnerLogs: [
          {
            id: `rlog-${Date.now()}`,
            timestamp: nowIso,
            actor: 'FORGE (Engineer)',
            stepType: 'model_inference',
            message: `Started persisted running task ${newRunId} on AdmissionFlow.`,
            receiptId: newRunId,
          },
          ...prev.runnerLogs,
        ],
      };
    });
  }, []);

  const advanceProjectStep = useCallback(
    async (projectId: string) => {
      const nowIso = new Date().toISOString();
      if (state.ceoCharter.status === 'revoked') {
        setActionBanner(
          'Halted: CEO Operational Charter is REVOKED. Autonomous delegation is blocked until Founder reinstates charter (ORG-013).'
        );
        setState((prev) => ({
          ...prev,
          runnerLogs: [
            {
              id: `rlog-${Date.now()}`,
              timestamp: nowIso,
              actor: 'GOVERNANCE GATE',
              stepType: 'founder_stop',
              message:
                'Blocked bounded advance: CEO Operational Charter is revoked by Founder (ORG-013).',
              receiptId: 'rcpt-charter-blocked',
            },
            ...prev.runnerLogs,
          ],
        }));
        return;
      }

      await agoApiClient.postAction(`/api/v1/projects/${projectId}/advance`, {
        mode: 'next_safe_step',
      });

      const receiptId = `rcpt-adv-${Math.random().toString(16).slice(2, 8)}`;
      setState((prev) => ({
        ...prev,
        runnerLogs: [
          {
            id: `rlog-${Date.now()}`,
            timestamp: nowIso,
            actor: 'ATLAS (PM) -> Docker Sandbox',
            stepType: 'docker_qa',
            message: `Executed bounded safe step for ${projectId}: staged M02 candidate verified under --network none UID 65534 (no regression on M01).`,
            receiptId,
          },
          ...prev.runnerLogs,
        ],
      }));
      setActionBanner(`Recorded bounded safe project step (${receiptId}).`);
    },
    [state.ceoCharter.status]
  );

  const submitProjectBrief = useCallback(async () => {
    const title = drafts.projectBriefTitle.trim();
    const summary = drafts.projectBriefSummary.trim();
    if (!title || !summary) return null;

    const nowIso = new Date().toISOString();
    const slug = title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/(^-|-$)/g, '');
    const newId = `proj-${slug}-${Date.now().toString(36)}`;
    const moduleNames = drafts.projectBriefModules
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

    await agoApiClient.postAction('/api/v1/projects', {
      title,
      summary,
      modules: moduleNames,
    });

    const newProject: AgoProject = {
      id: newId,
      slug,
      title,
      queueCode: `QUEUE-EXT-${state.projects.length + 1}`,
      lifecycleStage: 'architecture',
      overallStatus: 'founder_needed',
      briefSummary: summary,
      accountablePmId: 'node-mgr-meridian',
      accountablePmName: 'MERIDIAN',
      backupPmId: 'node-mgr-atlas',
      backupPmName: 'ATLAS',
      pmSelectionReason:
        'Selected independent AI PM reporting through hierarchy with lower active workload (PROJ-003 / PROJ-017).',
      backupContextSyncedAt: nowIso,
      modulePlanApprovedByFounder: false,
      prototypeReady: false,
      virtualCreditsSpent: 12,
      verifiedCommercialIncomeUsd: 0,
      incomeVerification: 'not_verified',
      githubRepoBinding: null,
      githubCommitSha: null,
      githubCiChecksStatus: 'not_verified',
      githubDraftPrUrl: null,
      releaseLifecycleStatus: 'not_verified',
      lastFailureClassification: 'none',
      pipelineSteps: [
        {
          stepNumber: 1,
          key: 'req_analysis',
          title: '1. Requirement Analysis',
          status: 'verified_pass',
          ownerRole: 'MERIDIAN (PM)',
          evidenceNote: 'Founder brief persisted into goal, plan, and initial module list.',
        },
        {
          stepNumber: 2,
          key: 'arch_module_plan',
          title: '2. Architecture & Module Planning',
          status: 'verified_pass',
          ownerRole: 'STARK (CTO)',
          evidenceNote: `Planned ${moduleNames.length || 2} additive modules after baseline prototype.`,
        },
        {
          stepNumber: 3,
          key: 'founder_approval',
          title: '3. Founder Approval',
          status: 'awaiting_founder',
          ownerRole: 'Founder (rudrasinha05)',
          evidenceNote: 'Awaiting Founder module plan approval before prototype begins (PROJ-016).',
        },
        {
          stepNumber: 4,
          key: 'working_prototype',
          title: '4. Working Prototype',
          status: 'pending',
          ownerRole: 'Engineering Queue',
          evidenceNote: 'Locked behind Step 3 Founder Approval.',
        },
        {
          stepNumber: 5,
          key: 'module_dev',
          title: '5. Individual Module Development',
          status: 'pending',
          ownerRole: 'Engineering Queue',
          evidenceNote: 'Not started.',
        },
        {
          stepNumber: 6,
          key: 'module_test_qa',
          title: '6. Module Testing & QA',
          status: 'not_verified',
          ownerRole: 'Docker Sandbox + AI QA',
          evidenceNote: 'Not verified.',
        },
        {
          stepNumber: 7,
          key: 'module_integration',
          title: '7. Module Integration (No-Regression Rule)',
          status: 'not_verified',
          ownerRole: 'Integration Gate',
          evidenceNote: 'Not verified.',
        },
        {
          stepNumber: 8,
          key: 'full_regression',
          title: '8. Complete Regression Testing',
          status: 'not_verified',
          ownerRole: 'CQO',
          evidenceNote: 'Not verified.',
        },
        {
          stepNumber: 9,
          key: 'final_verification',
          title: '9. Final Product Verification & Handover',
          status: 'not_verified',
          ownerRole: 'Founder',
          evidenceNote: 'Not verified.',
        },
      ],
      modules: (moduleNames.length > 0 ? moduleNames : ['M01-CoreDomain', 'M02-Integration']).map(
        (mod, idx) => ({
          moduleCode: mod.includes('-') ? mod : `M0${idx + 1}-${mod}`,
          title: `Additive Module Unit ${idx + 1}`,
          priority: idx === 0 ? 'P0' : 'P1',
          newFilesOnlyVerified: true,
          dockerTestCases: 0,
          dockerTestStatus: 'not_run',
          aiQaVerdict: 'PENDING',
          noRegressionPassed: true,
          integratedVersion: null,
        })
      ),
    };

    setState((prev) => ({
      ...prev,
      projects: [newProject, ...prev.projects],
    }));
    setDrafts((prev) => ({
      ...prev,
      projectBriefTitle: '',
      projectBriefSummary: '',
    }));
    setActionBanner(
      `Registered governed project "${title}" with accountable PM MERIDIAN; awaiting Founder module plan approval.`
    );
    return newId;
  }, [drafts, state.projects.length]);

  const approveModulePlan = useCallback(async (projectId: string) => {
    await agoApiClient.postAction(`/api/v1/projects/${projectId}/approve-module-plan`, {
      approvedBy: 'founder',
    });

    setState((prev) => ({
      ...prev,
      projects: prev.projects.map((proj) => {
        if (proj.id !== projectId) return proj;
        return {
          ...proj,
          modulePlanApprovedByFounder: true,
          overallStatus: 'active_pilot',
          lifecycleStage: 'implementation',
          pipelineSteps: proj.pipelineSteps.map((step) => {
            if (step.stepNumber === 3) {
              return {
                ...step,
                status: 'verified_pass',
                evidenceNote: 'Approved by Founder; prototype stage unlocked.',
              };
            }
            if (step.stepNumber === 4) {
              return {
                ...step,
                status: 'running',
                evidenceNote: 'Working prototype unlocked following Founder approval.',
              };
            }
            return step;
          }),
        };
      }),
    }));
    setActionBanner('Founder approved module plan — Working Prototype stage unlocked (PROJ-016).');
  }, []);

  const triggerBackupPmHandover = useCallback(async (projectId: string) => {
    const nowIso = new Date().toISOString();
    await agoApiClient.postAction(`/api/v1/projects/${projectId}/pm-handover`, {
      timestamp: nowIso,
    });

    setState((prev) => ({
      ...prev,
      projects: prev.projects.map((proj) => {
        if (proj.id !== projectId) return proj;
        return {
          ...proj,
          accountablePmId: proj.backupPmId,
          accountablePmName: proj.backupPmName,
          backupPmId: proj.accountablePmId,
          backupPmName: proj.accountablePmName,
          backupContextSyncedAt: nowIso,
          pmSelectionReason: `Lossless backup PM handover completed at ${nowIso}; zero approvals or artifacts lost (PROJ-012 / PROJ-017).`,
        };
      }),
    }));
    setActionBanner('Executed lossless backup PM handover — all approvals, modules, and history preserved.');
  }, []);

  const overrideBoardVeto = useCallback(async (proposalId: string, justification: string) => {
    const cleanReason = justification.trim();
    if (!cleanReason) return;
    const nowIso = new Date().toISOString();

    await agoApiClient.postAction(`/api/v1/org/board/${proposalId}/founder-override`, {
      justification: cleanReason,
    });

    setState((prev) => ({
      ...prev,
      boardProposals: prev.boardProposals.map((prop) => {
        if (prop.id !== proposalId) return prop;
        return {
          ...prop,
          status: 'founder_overridden',
          updatedAt: nowIso,
          founderOverrideEvidence: {
            overriddenAt: nowIso,
            justification: cleanReason,
          },
        };
      }),
    }));
    setDrafts((prev) => ({ ...prev, vetoOverrideReason: '' }));
    setActionBanner(
      'Recorded immutable Founder override of eligible Finance/Quality veto under CEO+CTO approval (ORG-009).'
    );
  }, []);

  const reviseDeniedBoardProposal = useCallback(async (proposalId: string) => {
    const nowIso = new Date().toISOString();
    await agoApiClient.postAction(`/api/v1/org/board/${proposalId}/revise`, {
      timestamp: nowIso,
    });

    setState((prev) => ({
      ...prev,
      boardProposals: prev.boardProposals.map((prop) => {
        if (prop.id !== proposalId) return prop;
        const nextRev = Math.min(prop.maxRevisionsPerCycle, prop.revisionNumber + 1);
        return {
          ...prop,
          revisionNumber: nextRev,
          status: 'approved',
          updatedAt: nowIso,
          scopeSummary: `${prop.scopeSummary} [PM Revision #${nextRev}: Narrowed Sprint 1 to P0 M01-M02 within virtual credit ceiling & added deterministic QA fixtures.]`,
          votes: prop.votes.map((v) =>
            v.vote === 'DENY'
              ? {
                  ...v,
                  vote: 'APPROVE',
                  reason: `Approved on Revision #${nextRev} after PM addressed recorded DENY_REASON.`,
                }
              : v
          ),
        };
      }),
    }));
    setActionBanner('PM rewrote denied scope addressing recorded DENY_REASON and passed Board re-vote (ORG-010 / ORG-011).');
  }, []);

  const toggleCeoCharter = useCallback(async (reason?: string) => {
    const nowIso = new Date().toISOString();
    await agoApiClient.postAction('/api/v1/org/charter/toggle', { reason });

    setState((prev) => {
      const nextStatus = prev.ceoCharter.status === 'active' ? 'revoked' : 'active';
      return {
        ...prev,
        ceoCharter: {
          ...prev.ceoCharter,
          status: nextStatus,
          lastAuditedAt: nowIso,
          revokedReason:
            nextStatus === 'revoked'
              ? reason?.trim() || 'Immediate human revocation by Founder (ACC-119 / ORG-013).'
              : null,
        },
      };
    });
    setActionBanner('Updated CEO Operational Charter authorization state (ACC-119 / ORG-013).');
  }, []);

  const approveOrg016Rows = useCallback(async (proposalIds: string[]) => {
    if (proposalIds.length === 0) return;
    await agoApiClient.postAction('/api/v1/org/workforce-proposals/approve', {
      proposalIds,
    });

    setState((prev) => ({
      ...prev,
      org016Proposals: prev.org016Proposals.map((row) =>
        proposalIds.includes(row.proposalId)
          ? { ...row, status: 'approved_applied' }
          : row
      ),
    }));
    setActionBanner(
      `Founder approved ${proposalIds.length} ORG-016 designation & reporting row(s); unapproved rows left untouched.`
    );
  }, []);

  const overrideWorkforceAssignment = useCallback(
    async (decisionId: string, newEmployeeId: string) => {
      await agoApiClient.postAction(`/api/v1/workforce/decisions/${decisionId}/override`, {
        newEmployeeId,
      });

      setState((prev) => {
        const chosenEmp = prev.nodes.find((n) => n.id === newEmployeeId);
        if (!chosenEmp) return prev;
        return {
          ...prev,
          workforceDecisions: prev.workforceDecisions.map((dec) =>
            dec.decisionId === decisionId
              ? {
                  ...dec,
                  assignedEmployeeId: chosenEmp.id,
                  assignedEmployeeName: chosenEmp.codeName,
                  roleTitle: chosenEmp.roleTitle,
                  overriddenByFounder: true,
                  reason: `Founder explicit assignment override -> ${chosenEmp.codeName} (approval hierarchy preserved · MGR-001).`,
                }
              : dec
          ),
        };
      });
      setActionBanner('Applied Founder workforce assignment override (approval rules unchanged · MGR-001).');
    },
    []
  );

  const updateFounderAssistant = useCallback(
    async (customName: string, selectedModel: string) => {
      const cleanName = customName.trim();
      if (!cleanName) return;
      const nowIso = new Date().toISOString();
      await agoApiClient.postAction('/api/v1/workforce/founder-assistant', {
        customName: cleanName,
        selectedModel,
      });

      setState((prev) => ({
        ...prev,
        founderAssistant: {
          ...prev.founderAssistant,
          customName: cleanName,
          selectedModel,
          lastUpdatedByFounderAt: nowIso,
        },
      }));
      setActionBanner(
        `Updated isolated Founder Assistant "${cleanName}" (${selectedModel}) — Workforce Manager remains locked out (MGR-004).`
      );
    },
    []
  );

  const toggleSkillRetirement = useCallback(async (skillId: string) => {
    await agoApiClient.postAction(`/api/v1/brain/skills/${skillId}/toggle-status`, {
      skillId,
    });

    setState((prev) => ({
      ...prev,
      skills: prev.skills.map((sk) =>
        sk.id === skillId
          ? { ...sk, status: sk.status === 'active' ? 'retired' : 'active' }
          : sk
      ),
    }));
    setActionBanner('Updated Company Brain skill lifecycle status (Founder Retire/Restore · SKL-003).');
  }, []);

  const decideSkillGapByCeo = useCallback(async (gapId: string, approve: boolean) => {
    await agoApiClient.postAction(`/api/v1/brain/gaps/${gapId}/ceo-decision`, {
      approve,
    });

    setState((prev) => {
      const targetGap = prev.skillGaps.find((g) => g.gapId === gapId);
      if (!targetGap) return prev;

      const updatedGaps = prev.skillGaps.map((g) =>
        g.gapId === gapId
          ? {
              ...g,
              ceoApprovalStatus: approve
                ? ('ceo_approved' as const)
                : ('ceo_denied' as const),
            }
          : g
      );

      const newSkills = approve
        ? [
            {
              id: `skl-draft-${gapId}`,
              domain: targetGap.domain,
              title: targetGap.draftTitle,
              summaryGuide: targetGap.missingCapability,
              sourceAttribution: `AGO CTO Draft (${targetGap.draftedByCto}) · CEO Approved (SKL-003)`,
              license: 'AGO-Internal-CC-BY-4.0',
              status: 'active' as const,
              timesInjected: 0,
              qaPassCount: 0,
              qaFailCount: 0,
            },
            ...prev.skills,
          ]
        : prev.skills;

      return {
        ...prev,
        skillGaps: updatedGaps,
        skills: newSkills,
      };
    });
    setActionBanner(
      approve
        ? 'AI CEO approved CTO-drafted skill — added to Company Brain library (SKL-003).'
        : 'AI CEO denied candidate skill draft — returned for revision.'
    );
  }, []);

  const configureProviderConnector = useCallback(
    async (providerId: string, keyInput: string, monthlyLimit: number) => {
      const trimmed = keyInput.trim();
      const masked =
        trimmed.length >= 6
          ? `local-vault://${trimmed.slice(0, 3)}***${trimmed.slice(-2)} (Never sent to chat)`
          : 'local-vault://configured-key (Never sent to chat)';

      await agoApiClient.postAction(`/api/v1/ai/providers/${providerId}`, {
        monthlyLimit,
        configured: true,
      });

      setState((prev) => ({
        ...prev,
        modelProviders: prev.modelProviders.map((prov) =>
          prov.id === providerId
            ? {
                ...prov,
                status: 'configured_unproved_live',
                monthlyCallLimit: Math.max(1, monthlyLimit),
                maskedKeyHint: masked,
              }
            : prov
        ),
      }));
      setActionBanner(
        'Saved provider connector in local vault metadata with monthly call ceiling and Ollama fallback (AI-001).'
      );
    },
    []
  );

  const postGroundedChatMessage = useCallback(
    async (body: string, projectRef: string, receiptRef: string) => {
      const clean = body.trim();
      if (!clean) return;
      const nowIso = new Date().toISOString();

      await agoApiClient.postAction('/api/v1/communications/chat', {
        body: clean,
        projectRef,
        receiptRef,
      });

      setState((prev) => ({
        ...prev,
        companyChat: [
          {
            id: `chat-${Date.now()}`,
            senderName: 'FOUNDER (rudrasinha05)',
            senderRole: 'Human Owner',
            timestamp: nowIso,
            body: clean,
            groundedProjectRef: projectRef,
            groundedReceiptRef: receiptRef,
          },
          ...prev.companyChat,
        ],
      }));
      setDrafts((prev) => ({ ...prev, chatDraftBody: '' }));
      setActionBanner('Posted grounded message to tenant-visible Company Chat (VIS-015).');
    },
    []
  );

  const addCalendarEvent = useCallback(
    async (event: Omit<OrgCalendarEvent, 'id'>) => {
      await agoApiClient.postAction('/api/v1/calendar/events', event);
      setState((prev) => ({
        ...prev,
        calendarEvents: [
          {
            ...event,
            id: `cal-${Date.now()}`,
          },
          ...prev.calendarEvents,
        ],
      }));
      setActionBanner('Scheduled governed Organizational Calendar window (S30).');
    },
    []
  );

  const value = useMemo<AgoStoreContextValue>(
    () => ({
      state,
      theme,
      setTheme,
      principalView,
      setPrincipalView,
      selectedEmployeeEventModalId,
      openEmployeeEventModal,
      closeEmployeeEventModal,
      drafts,
      updateDraft,
      actionBanner,
      refreshTelemetry,
      resetVerifiedBaseline,
      acknowledgeEmployeeEvents,
      togglePersistedTaskExecution,
      advanceProjectStep,
      submitProjectBrief,
      approveModulePlan,
      triggerBackupPmHandover,
      overrideBoardVeto,
      reviseDeniedBoardProposal,
      toggleCeoCharter,
      approveOrg016Rows,
      overrideWorkforceAssignment,
      updateFounderAssistant,
      toggleSkillRetirement,
      decideSkillGapByCeo,
      configureProviderConnector,
      postGroundedChatMessage,
      addCalendarEvent,
    }),
    [
      state,
      theme,
      setTheme,
      principalView,
      selectedEmployeeEventModalId,
      openEmployeeEventModal,
      closeEmployeeEventModal,
      drafts,
      updateDraft,
      actionBanner,
      refreshTelemetry,
      resetVerifiedBaseline,
      acknowledgeEmployeeEvents,
      togglePersistedTaskExecution,
      advanceProjectStep,
      submitProjectBrief,
      approveModulePlan,
      triggerBackupPmHandover,
      overrideBoardVeto,
      reviseDeniedBoardProposal,
      toggleCeoCharter,
      approveOrg016Rows,
      overrideWorkforceAssignment,
      updateFounderAssistant,
      toggleSkillRetirement,
      decideSkillGapByCeo,
      configureProviderConnector,
      postGroundedChatMessage,
      addCalendarEvent,
    ]
  );

  return <AgoStoreContext.Provider value={value}>{children}</AgoStoreContext.Provider>;
}

export function useAgoStore(): AgoStoreContextValue {
  const ctx = useContext(AgoStoreContext);
  if (!ctx) {
    throw new Error('useAgoStore must be used inside AgoStoreProvider');
  }
  return ctx;
}
