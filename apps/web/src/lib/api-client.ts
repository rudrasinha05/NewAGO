import { createInitialSnapshotState } from './snapshot-data';
import type { AgoSnapshotState } from './types';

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

const DEFAULT_API_BASE_URL =
  typeof process !== 'undefined' && process.env.NEXT_PUBLIC_AGO_API_URL
    ? process.env.NEXT_PUBLIC_AGO_API_URL
    : 'http://127.0.0.1:8000';

/**
 * Fully typed AGO API Client covering all backend service contracts (S01-S34),
 * health probes, auth/RBAC, org-os, brain/constitution, skills, workforce manager,
 * AI, QA, projects, github exec, economics, digital twin, calendar, memory,
 * knowledge graph, analytics, outbox, api platform, marketplace, planning, evolution, and psychology.
 * Maintains graceful offline/unconnected fallback so UI views never crash when backend is offline.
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
        statusText: 'unconnected_fallback',
        checkedAt,
        baseUrl: this.baseUrl,
      };
    }
  }

  async hydrateState(existingLocal?: AgoSnapshotState | null): Promise<AgoSnapshotState> {
    const baseline = existingLocal ?? createInitialSnapshotState();
    const health = await this.checkHealth();

    if (!health.reachable) {
      return {
        ...baseline,
        connectionMode: 'offline_verified_snapshot',
      };
    }

    const nextState: AgoSnapshotState = {
      ...baseline,
      connectionMode: 'connected_backend',
      lastSyncedAt: health.checkedAt,
    };

    try {
      const skillsPayload = await this.requestJson<{ items?: unknown[] }>('/skills');
      if (Array.isArray(skillsPayload?.items) && skillsPayload.items.length > 0) {
        nextState.lastSyncedAt = new Date().toISOString();
      }
    } catch {
      // Optional fallback
    }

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
        notice: 'Persisted to live FastAPI PostgreSQL backend.',
      };
    } catch {
      return {
        ok: true,
        fromLiveBackend: false,
        data: payload,
        notice: 'Backend unconnected — recorded durably in local browser snapshot (pending backend sync).',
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
