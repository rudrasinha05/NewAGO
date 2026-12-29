import type { VerificationStatus, WorkerExecutionState } from '@ago/ui';

export type PrincipalRoleView = 'founder' | 'department_head' | 'employee';

export type OrgNodeTier =
  | 'founder'
  | 'ceo'
  | 'board_seat'
  | 'dept_head'
  | 'manager'
  | 'employee'
  | 'project';

export interface PersistedRunReceipt {
  runId: string;
  taskId: string;
  projectId: string;
  projectTitle: string;
  stage: string;
  moduleCode?: string;
  modelUsed: string;
  skillsInjected: string[];
  startedAt: string;
  status: 'running' | 'completed' | 'failed';
  involvedChainNodeIds: string[];
}

export interface DurableEmployeeEvent {
  seq: number;
  eventId: string;
  timestamp: string;
  transition: string;
  projectTitle: string;
  summary: string;
  receiptId: string;
  modelUsed?: string;
}

export interface EmployeeHistoryEntry {
  attemptId: string;
  taskTitle: string;
  projectTitle: string;
  stage: string;
  modelUsed: string;
  skillsUsed: string[];
  qaVerdict: 'PASS' | 'FAIL' | 'PENDING' | 'NOT_RUN';
  virtualCredits: number;
  durationSec: number;
  recordedAt: string;
}

export interface OrgNode {
  id: string;
  codeName: string;
  roleTitle: string;
  tier: OrgNodeTier;
  department: string;
  reportsToId: string | null;
  coreResponsibilities: string;
  extraResponsibilities: string;
  skills: string[];
  executionState: WorkerExecutionState;
  activeProjectId: string | null;
  activeProjectTitle: string | null;
  persistedRun: PersistedRunReceipt | null;
  lifetimeEventCount: number;
  lastReadEventSeq: number;
  events: DurableEmployeeEvent[];
  history: EmployeeHistoryEntry[];
  workloadPct: number;
  availability: 'available' | 'busy_persisted_run' | 'blocked' | 'human_owner';
  escalationThreshold: string;
}

export type PipelineStepStatus =
  | 'verified_pass'
  | 'running'
  | 'awaiting_founder'
  | 'failed'
  | 'pending'
  | 'not_verified';

export interface PrototypePipelineStep {
  stepNumber: number;
  key: string;
  title: string;
  status: PipelineStepStatus;
  ownerRole: string;
  evidenceNote: string;
}

export interface ProjectModuleUnit {
  moduleCode: string;
  title: string;
  priority: 'P0' | 'P1' | 'P2';
  newFilesOnlyVerified: boolean;
  dockerTestCases: number;
  dockerTestStatus: 'passed' | 'failed' | 'not_run';
  aiQaVerdict: 'PASS' | 'FAIL' | 'PENDING';
  noRegressionPassed: boolean;
  integratedVersion: string | null;
}

export interface AgoProject {
  id: string;
  slug: string;
  title: string;
  queueCode: string;
  lifecycleStage:
    | 'discovery'
    | 'architecture'
    | 'implementation'
    | 'quality'
    | 'release'
    | 'queued';
  overallStatus: 'active_pilot' | 'foundation_active' | 'queued' | 'founder_needed';
  briefSummary: string;
  accountablePmId: string;
  accountablePmName: string;
  backupPmId: string;
  backupPmName: string;
  pmSelectionReason: string;
  backupContextSyncedAt: string;
  modulePlanApprovedByFounder: boolean;
  prototypeReady: boolean;
  virtualCreditsSpent: number;
  verifiedCommercialIncomeUsd: number;
  incomeVerification: VerificationStatus;
  githubRepoBinding: string | null;
  githubCommitSha: string | null;
  githubCiChecksStatus: VerificationStatus;
  githubDraftPrUrl: string | null;
  releaseLifecycleStatus: VerificationStatus;
  lastFailureClassification:
    | 'none'
    | 'board_denial'
    | 'engineering_candidate_invalid'
    | 'qa_fail'
    | 'timeout'
    | 'credit_ceiling'
    | 'unstaffed'
    | 'unknown_outcome';
  pipelineSteps: PrototypePipelineStep[];
  modules: ProjectModuleUnit[];
}

export interface BoardSeatVote {
  seatId: string;
  seatCode: string;
  agentName: string;
  domain: 'Chair / Strategy' | 'Architecture' | 'Finance' | 'Security & Risk' | 'Quality';
  vote: 'APPROVE' | 'DENY' | 'ABSTAIN';
  reason: string;
  vetoEligibleForFounderOverride: boolean;
}

export interface BoardProposalRecord {
  id: string;
  projectTitle: string;
  scopeSummary: string;
  revisionNumber: number;
  maxRevisionsPerCycle: number;
  status: 'denied_revising' | 'approved' | 'founder_overridden';
  submittedByPm: string;
  updatedAt: string;
  votes: BoardSeatVote[];
  founderOverrideEvidence: {
    overriddenAt: string;
    justification: string;
  } | null;
}

export interface CeoOperationalCharter {
  charterId: string;
  holderName: string;
  status: 'active' | 'revoked';
  scopedCapabilities: string[];
  termExpiresAt: string;
  virtualCreditCeiling: number;
  virtualCreditsUsed: number;
  lastAuditedAt: string;
  revokedReason: string | null;
}

export interface ConstitutionRule {
  articleCode: string;
  title: string;
  immutableLaw: string;
  precedenceLevel: 'CONSTITUTION_SUPREME';
  enforcedAcrossModules: boolean;
}

export interface DnaProfileItem {
  id: string;
  category: string;
  directive: string;
  version: string;
  founderApproved: boolean;
  subordinateToArticle: string;
}

export interface Org016AlignmentRow {
  proposalId: string;
  employeeId: string;
  employeeName: string;
  currentDesignation: string;
  proposedDesignation: string;
  currentManagerName: string;
  proposedManagerName: string;
  proposedDepartment: string;
  matchedSkills: string[];
  preservesHistoryAndId: boolean;
  status: 'pending_founder' | 'approved_applied';
}

export interface WorkforceAssignmentDecision {
  decisionId: string;
  projectId: string;
  projectTitle: string;
  stage: string;
  assignedEmployeeId: string;
  assignedEmployeeName: string;
  roleTitle: string;
  reason: string;
  pastQaPassRatePct: number;
  workloadAtAssignmentPct: number;
  overriddenByFounder: boolean;
  recordedAt: string;
}

export interface FounderAssistantConfig {
  assistantId: string;
  customName: string;
  selectedModel: string;
  isolatedToFounderOnly: true;
  workforceManagerAccessBlocked: true;
  lastUpdatedByFounderAt: string;
}

export type SkillDomain =
  | 'Software Development'
  | 'Design'
  | 'Graphics'
  | 'Product'
  | 'Project Management'
  | 'QA'
  | 'Data'
  | 'AI'
  | 'Business'
  | 'Opportunity Finding'
  | 'Marketing'
  | 'Sales'
  | 'Finance'
  | 'Legal'
  | 'HR'
  | 'Operations'
  | 'Research'
  | 'Writing'
  | 'Education'
  | 'Communication'
  | 'Politics & Public Policy';

export interface BrainSkill {
  id: string;
  domain: SkillDomain;
  title: string;
  summaryGuide: string;
  sourceAttribution: string;
  license: string;
  status: 'active' | 'retired';
}

export interface SkillsSummary {
  totalSkills: number;
  builtinSkillCount: number;
  domainCount: number;
  domains: Record<string, number>;
}

export interface PersistedTask {
  taskId: string;
  projectId: string;
  projectTitle: string;
  title: string;
  status: string;
  assignedNodeId?: string | null;
  stage?: string;
  moduleCode?: string;
  modelUsed?: string;
  startedAt?: string;
  updatedAt?: string;
  involvedChainNodeIds?: string[];
}

export interface SkillGapDraft {
  gapId: string;
  detectedInTask: string;
  domain: SkillDomain;
  missingCapability: string;
  draftedByCto: string;
  draftTitle: string;
  ceoApprovalStatus: 'pending_ceo' | 'ceo_approved' | 'ceo_denied';
  recordedAt: string;
}

export interface MemoryRecord {
  id: string;
  scope: 'employee' | 'department' | 'project' | 'company' | 'episodic';
  ownerLabel: string;
  summary: string;
  provenanceReceipt: string;
  retentionPolicy: string;
  redactionVerified: boolean;
  recordedAt: string;
}

export interface KnowledgeGraphNode {
  id: string;
  nodeType: 'fact' | 'policy' | 'artifact' | 'decision';
  label: string;
  verifiedBy: string;
  provenanceRef: string;
}

export interface KnowledgeGraphEdge {
  id: string;
  fromId: string;
  toId: string;
  relation: 'supports' | 'contradicts' | 'depends_on' | 'references';
}

export interface ModelProviderConnector {
  id: string;
  providerName: 'Ollama (Local)' | 'OpenAI' | 'Gemini' | 'Claude' | 'Groq';
  models: string[];
  status: 'verified_local' | 'configured_unproved_live' | 'not_configured';
  monthlyCallLimit: number;
  monthlyCallsUsed: number;
  virtualCreditsPerCall: number;
  fallbackToOllama: boolean;
  maskedKeyHint: string;
}

export interface ManagerModelDecision {
  id: string;
  taskKind: string;
  roleName: string;
  chosenProvider: string;
  chosenModel: string;
  rationale: string;
  virtualCreditsSpent: number;
  withinMonthlyLimit: boolean;
  timestamp: string;
}

export interface DockerQaSandboxReceipt {
  receiptId: string;
  projectTitle: string;
  stageOrModule: string;
  candidateSourceDigest: string;
  image: string;
  containerFlags: string;
  testCasesRun: number;
  outcome: 'FAIL' | 'PASS' | 'TIMEOUT_FAIL' | 'ZERO_TESTS_FAIL';
  failureCategory: string;
  sourceOnlyRepairAllowed: boolean;
  originalTestsImmutable: boolean;
  independentAiQaReceiptId: string;
  independentAiQaVerdict: 'PASS' | 'FAIL';
  executedAt: string;
}

export interface VirtualCreditDepartmentRow {
  department: string;
  allocatedCredits: number;
  consumedCredits: number;
  activeWorkers: number;
}

export interface MarketOpportunitySignal {
  id: string;
  projectOrVenture: string;
  thesis: string;
  classification: 'UNVALIDATED_HYPOTHESIS' | 'EVIDENCE_VALIDATED';
  verifiedCustomerReceiptsUsd: number;
}

export interface DigitalTwinScenarioResult {
  scenarioName: string;
  staffingDelta: number;
  monthlyModelCapDeltaPct: number;
  concurrentProjects: number;
  projectedVirtualCredits: number;
  scheduleRiskPct: number;
  bottleneckStage: string;
  uncertaintyBand: string;
  appliedToProduction: false;
}

export interface OrgCalendarEvent {
  id: string;
  title: string;
  category:
    | 'sprint_cycle'
    | 'release_freeze'
    | 'maintenance_window'
    | 'simulation_learning'
    | 'quiet_hours';
  windowLabel: string;
  visibility: 'tenant_visible' | 'founder_private';
  governanceRule: string;
}

export interface CompanyChatMessage {
  id: string;
  senderName: string;
  senderRole: string;
  timestamp: string;
  body: string;
  groundedProjectRef: string;
  groundedReceiptRef: string;
}

export interface PrivateManagerReport {
  id: string;
  reportType: 'blocker' | 'doubt' | 'module-done' | 'phase-done';
  fromEmployeeId: string;
  fromEmployeeName: string;
  toManagerId: string;
  toManagerName: string;
  projectTitle: string;
  summary: string;
  receiptRef: string;
  timestamp: string;
}

export interface MarketplaceAsset {
  id: string;
  title: string;
  assetKind: 'agent_template' | 'workflow' | 'skill_pack' | 'dataset' | 'sdk_contract';
  publisherDept: string;
  version: string;
  license: string;
  approvalStatus: 'approved_internal' | 'review_pending';
  reusesCount: number;
}

export interface ApiPlatformEndpoint {
  id: string;
  method: 'GET' | 'POST' | 'PATCH';
  path: string;
  boundedContext: string;
  rbacScope: string;
  version: 'v1';
}

export interface AdvanceRunnerLogEntry {
  id: string;
  timestamp: string;
  actor: string;
  stepType: 'hierarchy_approval' | 'model_inference' | 'docker_qa' | 'board_gate' | 'founder_stop';
  message: string;
  receiptId: string;
}

export interface AgoSnapshotState {
  backendOnline: boolean;
  connectionMode: 'connected_backend' | 'offline';
  lastSyncedAt: string;
  nodes: OrgNode[];
  projects: AgoProject[];
  persistedTasks: PersistedTask[];
  boardProposals: BoardProposalRecord[];
  ceoCharter: CeoOperationalCharter | null;
  constitution: ConstitutionRule[];
  dnaProfile: DnaProfileItem[];
  org016Proposals: Org016AlignmentRow[];
  workforceDecisions: WorkforceAssignmentDecision[];
  founderAssistant: FounderAssistantConfig | null;
  skills: BrainSkill[];
  skillsSummary: SkillsSummary | null;
  skillGaps: SkillGapDraft[];
  memories: MemoryRecord[];
  knowledgeNodes: KnowledgeGraphNode[];
  knowledgeEdges: KnowledgeGraphEdge[];
  modelProviders: ModelProviderConnector[];
  modelDecisions: ManagerModelDecision[];
  qaReceipts: DockerQaSandboxReceipt[];
  creditCeiling: number;
  departmentCredits: VirtualCreditDepartmentRow[];
  marketSignals: MarketOpportunitySignal[];
  calendarEvents: OrgCalendarEvent[];
  companyChat: CompanyChatMessage[];
  privateManagerReports: PrivateManagerReport[];
  marketplaceAssets: MarketplaceAsset[];
  apiEndpoints: ApiPlatformEndpoint[];
  outboxBacklogCount: number;
  outboxDeadLetterCount: number;
  runnerLogs: AdvanceRunnerLogEntry[];
}
