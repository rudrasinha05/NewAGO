import type {
  AgoProject,
  AgoSnapshotState,
  BrainSkill,
  CeoOperationalCharter,
  OrgNode,
  OrgNodeTier,
  PersistedRunReceipt,
  PersistedTask,
  SkillDomain,
  SkillsSummary,
} from './types';

export interface ApiHealthStatus {
  reachable: boolean;
  statusText: string;
  checkedAt: string;
  baseUrl: string;
}

export interface ApiMutationResult<T> {
  ok: boolean;
  fromLiveBackend: boolean;
  data: T;
  notice: string;
}

export function createEmptyState(lastSyncedAt = ''): AgoSnapshotState {
  return {
    backendOnline: false,
    connectionMode: 'offline',
    lastSyncedAt,
    nodes: [],
    projects: [],
    persistedTasks: [],
    boardProposals: [],
    ceoCharter: null,
    constitution: [],
    dnaProfile: [],
    org016Proposals: [],
    workforceDecisions: [],
    founderAssistant: null,
    skills: [],
    skillsSummary: null,
    skillGaps: [],
    memories: [],
    knowledgeNodes: [],
    knowledgeEdges: [],
    modelProviders: [],
    modelDecisions: [],
    qaReceipts: [],
    creditCeiling: 0,
    departmentCredits: [],
    marketSignals: [],
    calendarEvents: [],
    companyChat: [],
    privateManagerReports: [],
    marketplaceAssets: [],
    apiEndpoints: [],
    outboxBacklogCount: 0,
    outboxDeadLetterCount: 0,
    runnerLogs: [],
  };
}

const VALID_TIERS: OrgNodeTier[] = [
  'founder',
  'ceo',
  'board_seat',
  'dept_head',
  'manager',
  'employee',
  'project',
];

function asRecord(v: unknown): Record<string, unknown> {
  return typeof v === 'object' && v !== null ? (v as Record<string, unknown>) : {};
}

function asString(v: unknown, fallback = ''): string {
  return typeof v === 'string' ? v : fallback;
}

function asNumber(v: unknown, fallback = 0): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : fallback;
}

function mapTier(raw: unknown): OrgNodeTier {
  const s = asString(raw, '').toLowerCase();
  if (VALID_TIERS.includes(s as OrgNodeTier)) return s as OrgNodeTier;
  if (s.includes('founder') || s.includes('owner')) return 'founder';
  if (s.includes('ceo')) return 'ceo';
  if (s.includes('board')) return 'board_seat';
  if (s.includes('head') || s.includes('cto') || s.includes('cfo') || s.includes('cqo')) return 'dept_head';
  if (s.includes('manager') || s.includes('pm')) return 'manager';
  if (s.includes('project')) return 'project';
  return 'employee';
}

function mapTasks(raw: unknown): PersistedTask[] {
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray(asRecord(raw).tasks)
      ? (asRecord(raw).tasks as unknown[])
      : Array.isArray(asRecord(raw).items)
        ? (asRecord(raw).items as unknown[])
        : [];

  return list.map((item, idx) => {
    const r = asRecord(item);
    const chain = Array.isArray(r.involved_chain_node_ids)
      ? (r.involved_chain_node_ids as unknown[]).filter((x): x is string => typeof x === 'string')
      : Array.isArray(r.involvedChainNodeIds)
        ? (r.involvedChainNodeIds as unknown[]).filter((x): x is string => typeof x === 'string')
        : undefined;
    return {
      taskId: asString(r.task_id ?? r.taskId ?? r.id, `task-${idx}`),
      projectId: asString(r.project_id ?? r.projectId, ''),
      projectTitle: asString(r.project_title ?? r.projectTitle ?? r.project_id ?? r.projectId, ''),
      title: asString(r.title ?? r.name, ''),
      status: asString(r.status, 'pending').toLowerCase(),
      assignedNodeId:
        typeof r.assigned_node_id === 'string'
          ? r.assigned_node_id
          : typeof r.assigned_employee_id === 'string'
            ? r.assigned_employee_id
            : typeof r.assignedNodeId === 'string'
              ? r.assignedNodeId
              : null,
      stage: asString(r.stage, undefined as unknown as string) || undefined,
      moduleCode: asString(r.module_code ?? r.moduleCode, undefined as unknown as string) || undefined,
      modelUsed: asString(r.model_used ?? r.modelUsed, undefined as unknown as string) || undefined,
      startedAt: asString(r.started_at ?? r.startedAt, undefined as unknown as string) || undefined,
      updatedAt: asString(r.updated_at ?? r.updatedAt, undefined as unknown as string) || undefined,
      involvedChainNodeIds: chain,
    };
  });
}

function mapProjects(raw: unknown): AgoProject[] {
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray(asRecord(raw).projects)
      ? (asRecord(raw).projects as unknown[])
      : [];

  return list.map((item, idx) => {
    const r = asRecord(item);
    const id = asString(r.id ?? r.project_id, `proj-${idx}`);
    const title = asString(r.title ?? r.name, id);
    const statusRaw = asString(r.status ?? r.overall_status, 'queued').toLowerCase();
    const overallStatus: AgoProject['overallStatus'] = statusRaw.includes('founder')
      ? 'founder_needed'
      : statusRaw.includes('active') || statusRaw.includes('running')
        ? 'active_pilot'
        : statusRaw.includes('foundation')
          ? 'foundation_active'
          : 'queued';

    return {
      id,
      slug: asString(r.slug, id),
      title,
      queueCode: asString(r.queue_code ?? r.queueCode, id),
      lifecycleStage: (['discovery', 'architecture', 'implementation', 'quality', 'release', 'queued'].includes(
        asString(r.current_stage ?? r.lifecycleStage, '').toLowerCase()
      )
        ? asString(r.current_stage ?? r.lifecycleStage, 'queued').toLowerCase()
        : 'queued') as AgoProject['lifecycleStage'],
      overallStatus,
      briefSummary: asString(r.brief ?? r.briefSummary ?? r.summary, ''),
      accountablePmId: asString(r.accountable_pm_id ?? r.pm_id ?? r.accountablePmId, ''),
      accountablePmName: asString(r.accountable_pm_name ?? r.pm_name ?? r.accountablePmName, 'Unassigned'),
      backupPmId: asString(r.backup_pm_id ?? r.backupPmId, ''),
      backupPmName: asString(r.backup_pm_name ?? r.backupPmName, 'Unassigned'),
      pmSelectionReason: asString(r.pm_selection_reason ?? r.pmSelectionReason, ''),
      backupContextSyncedAt: asString(r.updated_at ?? r.backupContextSyncedAt, ''),
      modulePlanApprovedByFounder: Boolean(r.module_plan_approved_by_founder ?? r.modulePlanApprovedByFounder),
      prototypeReady: Boolean(r.prototype_ready ?? r.prototypeReady),
      virtualCreditsSpent: asNumber(r.virtual_credits_spent ?? r.virtualCreditsSpent, 0),
      verifiedCommercialIncomeUsd: asNumber(r.verified_commercial_income_usd ?? r.verifiedCommercialIncomeUsd, 0),
      incomeVerification: 'not_verified',
      githubRepoBinding: typeof r.github_repo === 'string' ? r.github_repo : null,
      githubCommitSha: typeof r.github_commit_sha === 'string' ? r.github_commit_sha : null,
      githubCiChecksStatus: 'not_verified',
      githubDraftPrUrl: typeof r.github_draft_pr_url === 'string' ? r.github_draft_pr_url : null,
      releaseLifecycleStatus: 'not_verified',
      lastFailureClassification: 'none',
      pipelineSteps: Array.isArray(r.pipelineSteps) ? (r.pipelineSteps as AgoProject['pipelineSteps']) : [],
      modules: Array.isArray(r.modules) ? (r.modules as AgoProject['modules']) : [],
    };
  });
}

function mapNodes(
  hierarchyRaw: unknown,
  employeesRaw: unknown,
  tasks: PersistedTask[]
): OrgNode[] {
  const hierList = Array.isArray(hierarchyRaw)
    ? hierarchyRaw
    : Array.isArray(asRecord(hierarchyRaw).nodes)
      ? (asRecord(hierarchyRaw).nodes as unknown[])
      : [];

  const empObj = asRecord(employeesRaw);
  const empList = Array.isArray(employeesRaw)
    ? employeesRaw
    : Array.isArray(empObj.items)
      ? (empObj.items as unknown[])
      : Array.isArray(empObj.employees)
        ? (empObj.employees as unknown[])
        : Object.values(empObj).filter((v) => typeof v === 'object' && v !== null);

  const combined = new Map<string, OrgNode>();
  const runningTasks = tasks.filter((t) => t.status === 'running');

  const ingest = (item: unknown, idx: number, defaultTier: OrgNodeTier) => {
    const r = asRecord(item);
    const id = asString(r.node_id ?? r.employee_id ?? r.id, '');
    if (!id) return;
    if (combined.has(id)) return;

    const matchingTask = runningTasks.find(
      (t) =>
        t.assignedNodeId === id ||
        (t.involvedChainNodeIds?.includes(id) && t.assignedNodeId === id)
    );

    const persistedRun: PersistedRunReceipt | null = matchingTask
      ? {
          runId: matchingTask.taskId,
          taskId: matchingTask.taskId,
          projectId: matchingTask.projectId,
          projectTitle: matchingTask.projectTitle,
          stage: matchingTask.stage ?? 'running',
          moduleCode: matchingTask.moduleCode,
          modelUsed: matchingTask.modelUsed ?? '',
          skillsInjected: [],
          startedAt: matchingTask.startedAt ?? matchingTask.updatedAt ?? '',
          status: 'running',
          involvedChainNodeIds: matchingTask.involvedChainNodeIds ?? [id],
        }
      : null;

    const skillsArr = Array.isArray(r.skills)
      ? (r.skills as unknown[]).filter((s): s is string => typeof s === 'string')
      : [];

    combined.set(id, {
      id,
      codeName: asString(r.code_name ?? r.codeName ?? r.name, id),
      roleTitle: asString(r.role_title ?? r.roleTitle ?? r.role ?? r.designation, ''),
      tier: r.tier || r.role ? mapTier(r.tier ?? r.role) : defaultTier,
      department: asString(r.department, ''),
      reportsToId:
        typeof r.reports_to === 'string'
          ? r.reports_to
          : typeof r.reports_to_id === 'string'
            ? r.reports_to_id
            : typeof r.reportsToId === 'string'
              ? r.reportsToId
              : typeof r.manager_id === 'string'
                ? r.manager_id
                : null,
      coreResponsibilities: asString(r.core_responsibilities ?? r.coreResponsibilities, ''),
      extraResponsibilities: asString(r.extra_responsibilities ?? r.extraResponsibilities, ''),
      skills: skillsArr,
      executionState: persistedRun ? 'running' : 'idle',
      activeProjectId: persistedRun ? persistedRun.projectId : null,
      activeProjectTitle: persistedRun ? persistedRun.projectTitle : null,
      persistedRun,
      lifetimeEventCount: asNumber(r.lifetime_event_count ?? r.lifetimeEventCount, 0),
      lastReadEventSeq: asNumber(r.last_read_event_seq ?? r.lastReadEventSeq, 0),
      events: [],
      history: [],
      workloadPct: asNumber(r.workload_pct ?? r.workloadPct, 0),
      availability: persistedRun ? 'busy_persisted_run' : 'available',
      escalationThreshold: asString(r.escalation_threshold ?? r.escalationThreshold, ''),
    });
    void idx;
  };

  hierList.forEach((item, idx) => ingest(item, idx, 'employee'));
  empList.forEach((item, idx) => ingest(item, idx, 'employee'));

  return Array.from(combined.values());
}

function mapSkills(raw: unknown): BrainSkill[] {
  const rec = asRecord(raw);
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray(rec.skills)
      ? (rec.skills as unknown[])
      : Array.isArray(rec.items)
        ? (rec.items as unknown[])
        : [];

  return list.map((item, idx) => {
    const r = asRecord(item);
    return {
      id: asString(r.skill_id ?? r.id, `skill-${idx}`),
      domain: asString(r.domain, 'Operations') as SkillDomain,
      title: asString(r.title ?? r.name, ''),
      summaryGuide: asString(r.summary ?? r.summaryGuide ?? r.guide ?? r.description, ''),
      sourceAttribution: asString(r.source ?? r.sourceAttribution, ''),
      license: asString(r.license, ''),
      status: asString(r.status, 'active').toLowerCase() === 'retired' ? 'retired' : 'active',
    };
  });
}

function mapSkillsSummary(raw: unknown): SkillsSummary | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = asRecord(raw);
  const domainsObj = asRecord(r.domains);
  const domains: Record<string, number> = {};
  for (const [k, v] of Object.entries(domainsObj)) {
    domains[k] = asNumber(v, 0);
  }
  return {
    totalSkills: asNumber(r.total_skills ?? r.totalSkills, 0),
    builtinSkillCount: asNumber(r.builtin_skill_count ?? r.builtinSkillCount, 0),
    domainCount: asNumber(r.domain_count ?? r.domainCount, Object.keys(domains).length),
    domains,
  };
}

function mapCharter(raw: unknown): CeoOperationalCharter | null {
  const rec = asRecord(raw);
  const list = Array.isArray(rec.charters) ? (rec.charters as unknown[]) : [];
  if (list.length === 0) return null;
  const c = asRecord(list[0]);
  return {
    charterId: asString(c.charter_id ?? c.charterId, ''),
    holderName: asString(c.ceo_node_id ?? c.holderName, 'CEO'),
    status: asString(c.status, 'active').toLowerCase() === 'revoked' ? 'revoked' : 'active',
    scopedCapabilities: Array.isArray(c.allowed_scopes)
      ? (c.allowed_scopes as unknown[]).filter((s): s is string => typeof s === 'string')
      : [],
    termExpiresAt: asString(c.expires_at ?? c.termExpiresAt, ''),
    virtualCreditCeiling: asNumber(c.budget_cap_credits ?? c.virtualCreditCeiling, 0),
    virtualCreditsUsed: asNumber(c.credits_used ?? c.virtualCreditsUsed, 0),
    lastAuditedAt: asString(c.updated_at ?? c.lastAuditedAt, ''),
    revokedReason: typeof c.revoked_reason === 'string' ? c.revoked_reason : null,
  };
}

const DEFAULT_API_BASE_URL =
  typeof process !== 'undefined' && process.env.NEXT_PUBLIC_AGO_API_URL
    ? process.env.NEXT_PUBLIC_AGO_API_URL
    : 'http://127.0.0.1:8000';

/**
 * Typed AGO API Client covering backend service contracts (S01-S34).
 * Strictly live-only: never falls back to invented/hardcoded snapshot data.
 */
export class AgoApiClient {
  public readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string = DEFAULT_API_BASE_URL, timeoutMs = 1800) {
    this.baseUrl = baseUrl.replace(/\/+$/, '');
    this.timeoutMs = timeoutMs;
  }

  private normalizePath(path: string): string {
    if (path.startsWith('/api/v1/')) {
      const sub = path.replace('/api/v1/', '');
      if (sub.startsWith('workforce')) return `/workforce/${sub.replace('workforce', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('projects')) return `/projects/${sub.replace('projects', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('org/board')) return `/org-os/board-debate/${sub.replace('org/board', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('org/charter')) return `/org-os/charters/${sub.replace('org/charter', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('org/workforce-proposals')) return `/org-os/designations/${sub.replace('org/workforce-proposals', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('brain')) return `/brain/${sub.replace('brain', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('ai')) return `/ai/${sub.replace('ai', '').replace(/^\/+/, '')}`;
      if (sub.startsWith('calendar')) return `/calendar/${sub.replace('calendar', '').replace(/^\/+/, '')}`;
      if (sub === 'communications/chat') return '/outbox/messages';
      if (sub.startsWith('communications')) return `/outbox/${sub.replace('communications', '').replace(/^\/+/, '')}`;
      return `/${sub}`;
    }
    return path;
  }

  async requestJson<T>(path: string, init?: RequestInit): Promise<T> {
    const controller = new AbortController();
    const timer = globalThis.setTimeout(() => controller.abort(), this.timeoutMs);
    const resolvedPath = this.normalizePath(path);

    try {
      const response = await fetch(`${this.baseUrl}${resolvedPath}`, {
        ...init,
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          ...(init?.headers ?? {}),
        },
        signal: controller.signal,
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status} ${response.statusText}`);
      }
      return (await response.json()) as T;
    } finally {
      globalThis.clearTimeout(timer);
    }
  }

  async checkHealth(): Promise<ApiHealthStatus> {
    const checkedAt = new Date().toISOString();
    try {
      const payload = await this.requestJson<{ status?: string }>('/health/ready');
      return {
        reachable: true,
        statusText: payload?.status ?? 'ready',
        checkedAt,
        baseUrl: this.baseUrl,
      };
    } catch {
      return {
        reachable: false,
        statusText: 'offline',
        checkedAt,
        baseUrl: this.baseUrl,
      };
    }
  }

  async listProjectTasks(): Promise<PersistedTask[]> {
    const res = await this.requestJson<unknown>('/projects/tasks');
    return mapTasks(res);
  }

  async getSkillsSummary(): Promise<SkillsSummary | null> {
    const res = await this.requestJson<unknown>('/skills/summary');
    return mapSkillsSummary(res);
  }

  async listSkills(): Promise<BrainSkill[]> {
    const res = await this.requestJson<unknown>('/skills');
    return mapSkills(res);
  }

  async getHierarchy(): Promise<unknown> {
    return this.requestJson<unknown>('/org-os/hierarchy');
  }

  async hydrateState(): Promise<AgoSnapshotState> {
    const health = await this.checkHealth();

    if (!health.reachable) {
      return createEmptyState(health.checkedAt);
    }

    const nextState = createEmptyState(health.checkedAt);
    nextState.backendOnline = true;
    nextState.connectionMode = 'connected_backend';

    const [
      projectsRes,
      tasksRes,
      skillsSummaryRes,
      skillsRes,
      hierarchyRes,
      employeesRes,
      chartersRes,
      outboxRes,
    ] = await Promise.allSettled([
      this.requestJson<unknown>('/projects'),
      this.listProjectTasks(),
      this.getSkillsSummary(),
      this.listSkills(),
      this.getHierarchy(),
      this.requestJson<unknown>('/workforce/employees'),
      this.requestJson<unknown>('/org-os/charters'),
      this.requestJson<unknown>('/outbox/pending'),
    ]);

    if (projectsRes.status === 'fulfilled') {
      nextState.projects = mapProjects(projectsRes.value);
    }
    if (tasksRes.status === 'fulfilled') {
      nextState.persistedTasks = tasksRes.value;
    }
    if (skillsSummaryRes.status === 'fulfilled') {
      nextState.skillsSummary = skillsSummaryRes.value;
    }
    if (skillsRes.status === 'fulfilled') {
      nextState.skills = skillsRes.value;
    }

    const hierarchyVal = hierarchyRes.status === 'fulfilled' ? hierarchyRes.value : [];
    const employeesVal = employeesRes.status === 'fulfilled' ? employeesRes.value : [];
    nextState.nodes = mapNodes(hierarchyVal, employeesVal, nextState.persistedTasks);

    if (chartersRes.status === 'fulfilled') {
      nextState.ceoCharter = mapCharter(chartersRes.value);
    }
    if (outboxRes.status === 'fulfilled') {
      const ob = asRecord(outboxRes.value);
      const items = Array.isArray(outboxRes.value)
        ? outboxRes.value
        : Array.isArray(ob.items)
          ? (ob.items as unknown[])
          : [];
      nextState.outboxBacklogCount = items.length;
    }

    nextState.lastSyncedAt = new Date().toISOString();
    return nextState;
  }

  async postAction<TPayload extends Record<string, unknown>>(
    endpoint: string,
    payload: TPayload
  ): Promise<ApiMutationResult<TPayload>> {
    try {
      const res = await this.requestJson<TPayload>(endpoint, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      return {
        ok: true,
        fromLiveBackend: true,
        data: res,
        notice: 'Persisted to live FastAPI backend.',
      };
    } catch {
      return {
        ok: false,
        fromLiveBackend: false,
        data: payload,
        notice: 'Backend offline — action was not saved.',
      };
    }
  }

  // ==========================================
  // 1. Health Probes
  // ==========================================
  async getLiveHealth(): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/health/live');
  }

  async getReadyHealth(requireDb?: boolean): Promise<Record<string, unknown>> {
    const query = requireDb !== undefined ? `?require_db=${requireDb}` : '';
    return this.requestJson<Record<string, unknown>>(`/health/ready${query}`);
  }

  // ==========================================
  // 2. Auth/RBAC & Org-OS Endpoints
  // ==========================================
  async getAuthStatus(): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/auth/status');
  }

  async evaluateBoardDebate(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/org-os/board-debate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async toggleCharter(payload?: Record<string, unknown>): Promise<Record<string, unknown>> {
    const charterId =
      typeof payload?.charterId === 'string'
        ? payload.charterId
        : typeof payload?.charter_id === 'string'
          ? payload.charter_id
          : undefined;

    if (charterId) {
      return this.requestJson<Record<string, unknown>>(`/org-os/charters/${charterId}/revoke`, {
        method: 'POST',
        body: JSON.stringify({
          tenant_id: typeof payload?.tenant_id === 'string' ? payload.tenant_id : 'default',
          actor_role: typeof payload?.actor_role === 'string' ? payload.actor_role : 'Founder',
          reason: typeof payload?.reason === 'string' ? payload.reason : 'Revoked via AGO console.',
        }),
      });
    }

    return this.requestJson<Record<string, unknown>>('/org-os/charters', {
      method: 'POST',
      body: JSON.stringify(payload ?? {}),
    });
  }

  async overrideBoardProposal(proposalId: string, justification: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/org-os/board-debate/${proposalId}/override`, {
      method: 'POST',
      body: JSON.stringify({
        tenant_id: 'default',
        actor_role: 'Founder',
        reason: justification,
      }),
    });
  }

  async reviseBoardProposal(proposalId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/org-os/board-debate/${proposalId}/resubmit`, {
      method: 'POST',
      body: JSON.stringify({
        tenant_id: 'default',
        revised_summary: `Revised at ${new Date().toISOString()}`,
        votes: [],
        ceo_approved: false,
        cto_approved: false,
      }),
    });
  }

  async approveWorkforceProposals(proposalIds: string[]): Promise<Record<string, unknown>> {
    const proposals: Record<string, unknown>[] = [];
    for (const proposalId of proposalIds) {
      const res = await this.requestJson<Record<string, unknown>>(`/org-os/designations/${proposalId}/decide`, {
        method: 'POST',
        body: JSON.stringify({
          tenant_id: 'default',
          actor_role: 'Founder',
          decision: 'approve',
          reason: 'Approved by Founder via AGO console.',
        }),
      });
      proposals.push(res);
    }
    return { proposals };
  }

  // ==========================================
  // 3. Brain/Constitution/DNA & Skills Endpoints
  // ==========================================
  async testPrecedence(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/brain/precedence', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async draftSkill(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/skills/draft', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async approveSkill(skillId: string, payload?: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/skills/${skillId}/approve`, {
      method: 'POST',
      body: JSON.stringify(payload ?? {}),
    });
  }

  async toggleSkillStatus(skillId: string, retire = true): Promise<Record<string, unknown>> {
    if (retire) {
      return this.requestJson<Record<string, unknown>>(`/skills/${skillId}/retire`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
    }
    return this.requestJson<Record<string, unknown>>(`/skills/${skillId}/restore`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  }

  async decideSkillGap(gapId: string, approve: boolean): Promise<Record<string, unknown>> {
    if (approve) {
      return this.requestJson<Record<string, unknown>>(`/skills/${gapId}/approve`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
    }
    return this.requestJson<Record<string, unknown>>(`/skills/${gapId}/deny`, {
      method: 'POST',
      body: JSON.stringify({
        reason: 'Denied by CEO via AGO console.',
        actor: 'JARVIS (CEO)',
      }),
    });
  }

  // ==========================================
  // 4. Workforce Manager Endpoints
  // ==========================================
  async listEmployees(): Promise<unknown[]> {
    const res = await this.requestJson<{ items?: unknown[] } | unknown[]>('/workforce/employees');
    return Array.isArray(res) ? res : (res?.items ?? []);
  }

  async acknowledgeEmployeeEvents(nodeId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/workforce/outcomes', {
      method: 'POST',
      body: JSON.stringify({
        employee_id: nodeId,
        task_id: `ack-${nodeId}`,
        qa_passed: true,
        detail: 'Acknowledged employee events.',
      }),
    });
  }

  async overrideWorkforceDecision(decisionId: string, newEmployeeId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/workforce/assign', {
      method: 'POST',
      body: JSON.stringify({
        employee_id: newEmployeeId,
        task_id: decisionId,
        actor_role: 'Founder',
      }),
    });
  }

  async configureFounderAssistant(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/workforce/founder-assistant', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  // ==========================================
  // 5. AI, QA, Projects & GitHub Exec Endpoints
  // ==========================================
  async listAIProviders(): Promise<unknown[]> {
    const res = await this.requestJson<{ providers?: unknown[] } | unknown[]>('/ai/providers');
    return Array.isArray(res) ? res : (res?.providers ?? []);
  }

  async configureAIProvider(providerId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/ai/providers/configure', {
      method: 'POST',
      body: JSON.stringify({
        provider: providerId,
        ...payload,
      }),
    });
  }

  async testAIProviderConnection(provider: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/ai/providers/${provider}/test`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  }

  async routeAIRequest(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/ai/route', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listAIReceipts(): Promise<unknown[]> {
    const res = await this.requestJson<{ receipts?: unknown[] } | unknown[]>('/ai/receipts');
    return Array.isArray(res) ? res : (res?.receipts ?? []);
  }

  async listAIDecisions(): Promise<unknown[]> {
    const res = await this.requestJson<{ decisions?: unknown[] } | unknown[]>('/ai/decisions');
    return Array.isArray(res) ? res : (res?.decisions ?? []);
  }

  async configureFounderAssistantModel(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/ai/founder-assistant/model', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async validateCandidate(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/ai/validate-candidate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getSandboxStatus(): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/qa/sandbox/status');
  }

  async listSandboxRuns(projectId?: string): Promise<unknown[]> {
    const query = projectId ? `?project_id=${projectId}` : '';
    const res = await this.requestJson<unknown[]>(`/qa/sandbox/runs${query}`);
    return Array.isArray(res) ? res : [];
  }

  async runSandboxTests(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/qa/sandbox/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listQAReviews(projectId?: string): Promise<unknown[]> {
    const query = projectId ? `?project_id=${projectId}` : '';
    const res = await this.requestJson<unknown[]>(`/qa/reviews${query}`);
    return Array.isArray(res) ? res : [];
  }

  async runIndependentQAReview(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/qa/reviews', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listAcceptances(projectId?: string): Promise<unknown[]> {
    const query = projectId ? `?project_id=${projectId}` : '';
    const res = await this.requestJson<unknown[]>(`/qa/acceptances${query}`);
    return Array.isArray(res) ? res : [];
  }

  async recordFounderReleaseDecision(acceptanceId: string, approved: boolean, founderId = 'founder-01'): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/qa/acceptances/${acceptanceId}/decision`, {
      method: 'POST',
      body: JSON.stringify({ approved, founderId }),
    });
  }

  async listRepairs(projectId?: string): Promise<unknown[]> {
    const query = projectId ? `?project_id=${projectId}` : '';
    const res = await this.requestJson<unknown[]>(`/qa/repairs${query}`);
    return Array.isArray(res) ? res : [];
  }

  async listProjects(): Promise<unknown[]> {
    const res = await this.requestJson<{ projects?: unknown[] } | unknown[]>('/projects');
    return Array.isArray(res) ? res : (res?.projects ?? []);
  }

  async intakeProject(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/projects/intake', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getProject(projectId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}`);
  }

  async approveModulePlan(projectId: string, approvedBy = 'founder'): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}/approve-plan`, {
      method: 'POST',
      body: JSON.stringify({ approvedBy }),
    });
  }

  async advanceProjectStep(projectId: string, mode = 'next_safe_step'): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}/step`, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    });
  }

  async advanceProject(projectId: string, payload?: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}/advance`, {
      method: 'POST',
      body: JSON.stringify(payload ?? { mode: 'next_safe_step' }),
    });
  }

  async recoverProject(projectId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}/recover`, {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId }),
    });
  }

  async triggerPmHandover(projectId: string, reason?: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}/pm-handover`, {
      method: 'POST',
      body: JSON.stringify({ timestamp: new Date().toISOString(), reason }),
    });
  }

  async overrideBoardVeto(projectId: string, reviewId: string, founderId: string, reason: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/projects/${projectId}/board-override`, {
      method: 'POST',
      body: JSON.stringify({ review_id: reviewId, founder_id: founderId, reason }),
    });
  }

  async listGithubBindings(): Promise<unknown[]> {
    const res = await this.requestJson<{ bindings?: unknown[] } | unknown[]>('/github/bindings');
    return Array.isArray(res) ? res : (res?.bindings ?? []);
  }

  async bindGithubRepo(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/bindings', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async commitGithubExact(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/commits', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listGithubCommits(): Promise<unknown[]> {
    const res = await this.requestJson<{ commits?: unknown[] } | unknown[]>('/github/commits');
    return Array.isArray(res) ? res : (res?.commits ?? []);
  }

  async reconcileGithubWrite(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/reconcile', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listPendingGithubOperations(): Promise<unknown[]> {
    const res = await this.requestJson<{ operations?: unknown[] } | unknown[]>('/github/operations/pending');
    return Array.isArray(res) ? res : (res?.operations ?? []);
  }

  async verifyGithubCI(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/ci/verify', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async createDraftPr(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/prs/draft', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listGithubPrs(): Promise<unknown[]> {
    const res = await this.requestJson<{ prs?: unknown[] } | unknown[]>('/github/prs');
    return Array.isArray(res) ? res : (res?.prs ?? []);
  }

  async classifyBranchPush(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/pushes/classify', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listReleases(): Promise<unknown[]> {
    const res = await this.requestJson<{ releases?: unknown[] } | unknown[]>('/github/releases');
    return Array.isArray(res) ? res : (res?.releases ?? []);
  }

  async proposeRelease(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/releases', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async approveRelease(releaseId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/github/releases/${releaseId}/approve`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  }

  async rollbackRelease(releaseId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/github/releases/${releaseId}/rollback`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  }

  async listBugs(): Promise<unknown[]> {
    const res = await this.requestJson<{ bugs?: unknown[] } | unknown[]>('/github/bugs');
    return Array.isArray(res) ? res : (res?.bugs ?? []);
  }

  async reportBug(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/github/bugs', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async updateBugStatus(bugId: string, status: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/github/bugs/${bugId}/status`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    });
  }

  // ==========================================
  // 6. Economics, Digital Twin, Calendar, Memory,
  //    Knowledge Graph, Analytics, Outbox, API Platform,
  //    Marketplace, Planning, Evolution & Psychology Endpoints
  // ==========================================
  async getEconomicsAccount(accountId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/economics/account/${accountId}`);
  }

  async simulateDigitalTwin(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/digital-twin/simulate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async createCalendarEvent(event: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/calendar/events', {
      method: 'POST',
      body: JSON.stringify(event),
    });
  }

  async addMemory(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/memory/items', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async addKnowledgeEntity(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/knowledge-graph/entities', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async recordAnalyticsMetric(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/analytics/metrics', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async listPendingOutbox(): Promise<unknown[]> {
    const res = await this.requestJson<{ items?: unknown[] } | unknown[]>('/outbox/pending');
    return Array.isArray(res) ? res : (res?.items ?? []);
  }

  async registerApiEndpoint(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/api-platform/endpoints', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async publishMarketplaceItem(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/marketplace/items', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async createPlanningItem(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/planning/items', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getEvolutionStatus(): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/evolution/status');
  }

  async getPsychologyAgent(agentId: string): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>(`/psychology/agent/${agentId}`);
  }

  async sendChatCommunication(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>('/outbox/messages', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }
}

export const agoApiClient = new AgoApiClient();
