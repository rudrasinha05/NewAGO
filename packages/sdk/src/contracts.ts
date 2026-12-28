/**
 * AGO Canonical Domain Contracts & Envelopes (S03, S04, S08, S29, S34, GIT-007, BUS-001).
 */

export type WorkerState =
  | "idle"
  | "proposed"
  | "waiting"
  | "running"
  | "failed"
  | "blocked"
  | "unknown"
  | "completed";

export type HierarchyTier =
  | "founder"
  | "ceo"
  | "department_head"
  | "manager"
  | "project_manager"
  | "senior_specialist"
  | "employee"
  | "independent_qa"
  | "founder_assistant";

export type BoardSeatCode = "CEO" | "CTO" | "CFO" | "CISO" | "CQO";

export type FailureCategory =
  | "none"
  | "board_denial"
  | "engineering_candidate_invalid"
  | "qa_fail"
  | "timeout"
  | "credit_exhausted"
  | "unstaffed"
  | "unknown_outcome";

/** GIT-007: Honest verification state; never fabricate green states. */
export type GitHubVerificationState =
  | "not_verified"
  | "bound_unpushed"
  | "commit_verified"
  | "ci_green"
  | "draft_pr_open"
  | "uncertain_needs_reconcile";

export type EnvelopeKind = "command" | "event" | "query" | "notification" | "approval";

export interface DomainMessageEnvelope<TPayload = Record<string, unknown>> {
  envelopeId: string;
  kind: EnvelopeKind;
  tenantId: string;
  sourceContext: string;
  targetContext: string;
  topic: string;
  idempotencyKey: string;
  actorId: string;
  correlationId: string;
  payload: TPayload;
  createdAt: string;
}

export interface ConstitutionalLawContract {
  law_id: string;
  title: string;
  immutable: boolean;
  tier: number;
}

export interface EmployeeContract {
  id: string;
  tenantId: string;
  employeeCode: string;
  displayName: string;
  designation: string;
  hierarchyTier: HierarchyTier;
  reportsToEmployeeId: string | null;
  isFounderAssistant: boolean;
  workerState: WorkerState;
  activeProjectId: string | null;
  activeProjectTitle: string | null;
  activeTaskId: string | null;
  lifetimeEventCount: number;
  unreadEventCount: number;
}

export interface ProjectModuleContract {
  id: string;
  projectId: string;
  moduleCode: string;
  sequenceOrder: number;
  isPrototype: boolean;
  priorityTier: "P0" | "P1" | "P2";
  title: string;
  moduleStatus:
    | "planned"
    | "approved"
    | "developing"
    | "testing"
    | "qa_review"
    | "integrated"
    | "failed_qa"
    | "regression_blocked";
  qaPassed: boolean;
  regressionPassed: boolean;
}

export interface ProjectContract {
  id: string;
  tenantId: string;
  slug: string;
  title: string;
  pmEmployeeId: string | null;
  backupPmEmployeeId: string | null;
  developmentStatus: string;
  reviewStatus: string;
  releaseStatus: string;
  maintenanceStatus: string;
  githubVerificationState: GitHubVerificationState;
  virtualCreditBudget: number;
  virtualCreditsSpent: number;
}

/** BUS-001: Virtual AI credits are strictly NOT real currency or customer revenue. */
export interface VirtualCreditSummaryContract {
  tenantId: string;
  budgetCredits: number;
  consumedCredits: number;
  remainingCredits: number;
  isRealCurrency: false;
  unitLabel: "virtual_ai_credits_not_money";
}

export interface HealthLiveResponse {
  status: "alive";
  service: string;
  version: string;
  env: string;
  loopback_bound: boolean;
  auto_migrate: boolean;
  timestamp: string;
}

export interface HealthReadyResponse {
  status: "ready" | "ready_degraded_no_db" | "not_ready";
  ready: boolean;
  service: string;
  version: string;
  strict_db_required: boolean;
  auto_migrate: false;
  migrations: {
    checksums_valid: boolean;
    versions_count: number;
    covered_tables_count: number;
    errors: string[];
  };
  database: {
    driver: string;
    connected: boolean;
    readonly_verified: boolean;
    latency_ms: number;
    applied_migration_count: number | null;
    error: string | null;
  };
  timestamp: string;
}

export interface ArchitectureSummaryResponse {
  version: string;
  layers: string[];
  governed_end_to_end_flow: string[];
  bounded_contexts: Array<{
    context_id: string;
    title: string;
    aggregates: string[];
    allowed_upstream_contexts: string[];
  }>;
  constitutional_laws: ConstitutionalLawContract[];
  database_schema: {
    checksums_valid: boolean;
    migration_versions: string[];
    table_count: number;
  };
}
