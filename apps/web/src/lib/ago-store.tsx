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
import { agoApiClient, createEmptyState } from './api-client';
import type {
  AgoSnapshotState,
  OrgCalendarEvent,
  PrincipalRoleView,
} from './types';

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
  projectBriefModules: '',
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
  clearLocalDrafts: () => void;
  acknowledgeEmployeeEvents: (nodeId: string) => Promise<void>;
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
  const [state, setState] = useState<AgoSnapshotState>(() => createEmptyState());
  const [theme, setThemeState] = useState<AgoThemeMode>('dark');
  const [principalView, setPrincipalView] = useState<PrincipalRoleView>('founder');
  const [selectedEmployeeEventModalId, setSelectedEmployeeEventModalId] = useState<string | null>(
    null
  );
  const [drafts, setDrafts] = useState<PersistentFormDrafts>(DEFAULT_DRAFTS);
  const [actionBanner, setActionBanner] = useState<string | null>(null);
  const [hydratedClient, setHydratedClient] = useState(false);

  const syncFromBackend = useCallback(async (showBanner = false) => {
    const hydrated = await agoApiClient.hydrateState();
    setState(hydrated);
    if (showBanner) {
      setActionBanner(
        hydrated.backendOnline
          ? `Synced with live FastAPI backend (${agoApiClient.baseUrl}) — active drafts preserved.`
          : `Backend offline (${agoApiClient.baseUrl}) — no fake fallback data shown.`
      );
    }
    return hydrated;
  }, []);

  // Hydrate theme + drafts locally, and fetch ALL domain data strictly from live backend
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
    } catch {
      // Ignore storage errors
    }

    setHydratedClient(true);
    void syncFromBackend(false);
  }, [syncFromBackend]);

  // Persist form drafts locally across refreshes (never domain data)
  useEffect(() => {
    if (!hydratedClient) return;
    try {
      window.localStorage.setItem(STORAGE_DRAFTS_KEY, JSON.stringify(drafts));
    } catch {
      // Ignore storage quota errors
    }
  }, [drafts, hydratedClient]);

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

  const refreshTelemetry = useCallback(async () => {
    await syncFromBackend(true);
  }, [syncFromBackend]);

  const clearLocalDrafts = useCallback(() => {
    setDrafts(DEFAULT_DRAFTS);
    setActionBanner('Cleared local form drafts.');
  }, []);

  const openEmployeeEventModal = useCallback((nodeId: string) => {
    setSelectedEmployeeEventModalId(nodeId);
  }, []);

  const closeEmployeeEventModal = useCallback(() => {
    setSelectedEmployeeEventModalId(null);
  }, []);

  const acknowledgeEmployeeEvents = useCallback(
    async (nodeId: string) => {
      const res = await agoApiClient.postAction(`/workforce/outcomes`, {
        employee_id: nodeId,
        task_id: `ack-${nodeId}`,
        qa_passed: true,
        detail: 'Acknowledged employee events.',
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Persisted employee event acknowledgement to backend.');
    },
    [syncFromBackend]
  );

  const advanceProjectStep = useCallback(
    async (projectId: string) => {
      if (!projectId) {
        setActionBanner('No project selected.');
        return;
      }
      if (state.ceoCharter?.status === 'revoked') {
        setActionBanner(
          'Halted: CEO Operational Charter is REVOKED. Autonomous delegation is blocked until Founder reinstates charter.'
        );
        return;
      }

      const res = await agoApiClient.postAction(`/projects/${projectId}/advance`, {
        max_steps: 1,
        max_hours: 1,
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner(`Executed bounded safe step on project ${projectId}.`);
    },
    [state.ceoCharter?.status, syncFromBackend]
  );

  const submitProjectBrief = useCallback(async () => {
    const title = drafts.projectBriefTitle.trim();
    const summary = drafts.projectBriefSummary.trim();
    if (!title || !summary) return null;

    const res = await agoApiClient.postAction('/projects/intake', {
      title,
      brief: summary,
    });
    if (!res.ok) {
      setActionBanner(res.notice);
      return null;
    }

    const created = res.data as Record<string, unknown>;
    const newId =
      typeof created.id === 'string'
        ? created.id
        : typeof created.project_id === 'string'
          ? created.project_id
          : null;

    setDrafts((prev) => ({
      ...prev,
      projectBriefTitle: '',
      projectBriefSummary: '',
    }));
    await syncFromBackend(false);
    setActionBanner(`Registered governed project "${title}" on live backend.`);
    return newId;
  }, [drafts.projectBriefSummary, drafts.projectBriefTitle, syncFromBackend]);

  const approveModulePlan = useCallback(
    async (projectId: string) => {
      const res = await agoApiClient.postAction(`/projects/${projectId}/approve-plan`, {
        founder_id: 'founder-01',
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Recorded Founder module plan approval on live backend.');
    },
    [syncFromBackend]
  );

  const triggerBackupPmHandover = useCallback(
    async (projectId: string) => {
      const res = await agoApiClient.postAction(`/projects/${projectId}/pm-handover`, {
        reason: 'Manual handover from console',
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Executed backup PM handover on live backend.');
    },
    [syncFromBackend]
  );

  const overrideBoardVeto = useCallback(
    async (proposalId: string, justification: string) => {
      const cleanReason = justification.trim();
      if (!cleanReason) return;
      const res = await agoApiClient.postAction(`/org-os/board-debate/${proposalId}/override`, {
        tenant_id: 'default',
        actor_role: 'Founder',
        reason: cleanReason,
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      setDrafts((prev) => ({ ...prev, vetoOverrideReason: '' }));
      await syncFromBackend(false);
      setActionBanner('Recorded Founder override on live backend.');
    },
    [syncFromBackend]
  );

  const reviseDeniedBoardProposal = useCallback(
    async (proposalId: string) => {
      const res = await agoApiClient.postAction(`/org-os/board-debate/${proposalId}/resubmit`, {
        tenant_id: 'default',
        revised_summary: `Revised at ${new Date().toISOString()}`,
        votes: [],
        ceo_approved: false,
        cto_approved: false,
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Submitted board proposal revision to live backend.');
    },
    [syncFromBackend]
  );

  const toggleCeoCharter = useCallback(
    async (reason?: string) => {
      const charterId = state.ceoCharter?.charterId;
      if (!charterId) {
        setActionBanner('No CEO Operational Charter exists on the backend yet.');
        return;
      }
      const res = await agoApiClient.postAction(`/org-os/charters/${charterId}/revoke`, {
        tenant_id: 'default',
        actor_role: 'Founder',
        reason: reason?.trim() || 'Revoked via AGO console.',
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Updated CEO Operational Charter on live backend.');
    },
    [state.ceoCharter?.charterId, syncFromBackend]
  );

  const approveOrg016Rows = useCallback(
    async (proposalIds: string[]) => {
      if (proposalIds.length === 0) return;
      for (const proposalId of proposalIds) {
        const res = await agoApiClient.postAction(`/org-os/designations/${proposalId}/decide`, {
          tenant_id: 'default',
          actor_role: 'Founder',
          decision: 'approve',
          reason: 'Approved by Founder via AGO console.',
        });
        if (!res.ok) {
          setActionBanner(res.notice);
          return;
        }
      }
      await syncFromBackend(false);
      setActionBanner(`Approved ${proposalIds.length} designation proposal(s) on live backend.`);
    },
    [syncFromBackend]
  );

  const overrideWorkforceAssignment = useCallback(
    async (decisionId: string, newEmployeeId: string) => {
      const res = await agoApiClient.postAction('/workforce/assign', {
        employee_id: newEmployeeId,
        task_id: decisionId,
        actor_role: 'Founder',
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Applied Founder workforce assignment override on live backend.');
    },
    [syncFromBackend]
  );

  const updateFounderAssistant = useCallback(
    async (customName: string, selectedModel: string) => {
      const cleanName = customName.trim();
      if (!cleanName) return;
      try {
        await agoApiClient.configureFounderAssistant({
          actor_role: 'Founder',
          name: cleanName,
          assigned_model: selectedModel,
        });
        await syncFromBackend(false);
        setActionBanner('Updated Founder Assistant on live backend.');
      } catch {
        setActionBanner('Backend offline — Founder Assistant update was not saved.');
      }
    },
    [syncFromBackend]
  );

  const toggleSkillRetirement = useCallback(
    async (skillId: string) => {
      const target = state.skills.find((s) => s.id === skillId);
      const endpoint =
        target?.status === 'retired' ? `/skills/${skillId}/restore` : `/skills/${skillId}/retire`;
      const res = await agoApiClient.postAction(endpoint, {});
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Updated skill lifecycle status on live backend.');
    },
    [state.skills, syncFromBackend]
  );

  const decideSkillGapByCeo = useCallback(
    async (gapId: string, approve: boolean) => {
      const endpoint = approve ? `/skills/${gapId}/approve` : `/skills/${gapId}/deny`;
      const res = await agoApiClient.postAction(
        endpoint,
        approve ? {} : { reason: 'Denied via AGO console.', actor: 'CEO' }
      );
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Recorded skill decision on live backend.');
    },
    [syncFromBackend]
  );

  const configureProviderConnector = useCallback(
    async (providerId: string, keyInput: string, monthlyLimit: number) => {
      const res = await agoApiClient.postAction('/ai/providers/configure', {
        provider: providerId,
        api_key_configured: keyInput.trim().length > 0,
        monthly_call_limit: Math.max(1, monthlyLimit),
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Saved AI provider configuration on live backend.');
    },
    [syncFromBackend]
  );

  const postGroundedChatMessage = useCallback(
    async (body: string, projectRef: string, receiptRef: string) => {
      const clean = body.trim();
      if (!clean) return;
      const res = await agoApiClient.postAction('/outbox/messages', {
        body: clean,
        project_ref: projectRef,
        receipt_ref: receiptRef,
      });
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      setDrafts((prev) => ({ ...prev, chatDraftBody: '' }));
      await syncFromBackend(false);
      setActionBanner('Posted message to live backend.');
    },
    [syncFromBackend]
  );

  const addCalendarEvent = useCallback(
    async (event: Omit<OrgCalendarEvent, 'id'>) => {
      const res = await agoApiClient.postAction('/calendar/events', event as unknown as Record<string, unknown>);
      if (!res.ok) {
        setActionBanner(res.notice);
        return;
      }
      await syncFromBackend(false);
      setActionBanner('Scheduled calendar event on live backend.');
    },
    [syncFromBackend]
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
      clearLocalDrafts,
      acknowledgeEmployeeEvents,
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
      clearLocalDrafts,
      acknowledgeEmployeeEvents,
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
