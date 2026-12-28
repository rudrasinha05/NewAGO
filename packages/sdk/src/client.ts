/**
 * Typed Loopback AGO SDK HTTP Client (S04 A04.05, S34 A34.06, LOC-009).
 */

import type {
  ArchitectureSummaryResponse,
  DomainMessageEnvelope,
  EnvelopeKind,
  HealthLiveResponse,
  HealthReadyResponse,
} from "./contracts";

export interface AgoClientOptions {
  baseUrl?: string;
  sessionToken?: string;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
}

export class AgoApiError extends Error {
  public readonly statusCode: number;
  public readonly errorCode: string;

  constructor(message: string, statusCode: number, errorCode = "ago_api_error") {
    super(message);
    this.name = "AgoApiError";
    this.statusCode = statusCode;
    this.errorCode = errorCode;
  }
}

export class AgoSdkClient {
  private readonly baseUrl: string;
  private readonly sessionToken?: string;
  private readonly fetchFn: typeof fetch;
  private readonly timeoutMs: number;

  constructor(options: AgoClientOptions = {}) {
    this.baseUrl = (options.baseUrl ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
    this.sessionToken = options.sessionToken;
    this.fetchFn = options.fetchImpl ?? fetch;
    this.timeoutMs = options.timeoutMs ?? 8000;
  }

  public async request<TResponse>(path: string, init: RequestInit = {}): Promise<TResponse> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    const headers: Record<string, string> = {
      Accept: "application/json",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(this.sessionToken ? { Authorization: `Bearer ${this.sessionToken}` } : {}),
    };

    try {
      const response = await this.fetchFn(`${this.baseUrl}${path}`, {
        ...init,
        headers: { ...headers, ...(init.headers as Record<string, string> | undefined) },
        signal: controller.signal,
      });

      if (!response.ok) {
        let code = "http_error";
        let detail = `HTTP ${response.status}`;
        try {
          const body = (await response.json()) as { error?: { code?: string; message?: string } };
          code = body.error?.code ?? code;
          detail = body.error?.message ?? detail;
        } catch {
          // Preserve status fallback when error body is non-JSON.
        }
        throw new AgoApiError(detail, response.status, code);
      }

      return (await response.json()) as TResponse;
    } finally {
      clearTimeout(timer);
    }
  }

  public getHealthLive(): Promise<HealthLiveResponse> {
    return this.request<HealthLiveResponse>("/health/live");
  }

  public getHealthReady(requireDb = false): Promise<HealthReadyResponse> {
    const qs = requireDb ? "?require_db=true" : "";
    return this.request<HealthReadyResponse>(`/health/ready${qs}`);
  }

  public getArchitectureSummary(): Promise<ArchitectureSummaryResponse> {
    return this.request<ArchitectureSummaryResponse>("/api/v1/architecture/summary");
  }
}

export function createMessageEnvelope<TPayload = Record<string, unknown>>(params: {
  envelopeId: string;
  kind: EnvelopeKind;
  tenantId: string;
  sourceContext: string;
  targetContext: string;
  topic: string;
  idempotencyKey: string;
  actorId: string;
  correlationId?: string;
  payload: TPayload;
}): DomainMessageEnvelope<TPayload> {
  if (!params.tenantId.trim() || !params.idempotencyKey.trim()) {
    throw new Error("DomainMessageEnvelope requires non-empty tenantId and idempotencyKey.");
  }
  return {
    envelopeId: params.envelopeId,
    kind: params.kind,
    tenantId: params.tenantId.trim(),
    sourceContext: params.sourceContext,
    targetContext: params.targetContext,
    topic: params.topic,
    idempotencyKey: params.idempotencyKey.trim(),
    actorId: params.actorId,
    correlationId: params.correlationId ?? params.envelopeId,
    payload: params.payload,
    createdAt: new Date().toISOString(),
  };
}
