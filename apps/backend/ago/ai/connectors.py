"""Multi-provider LLM connectors, monthly limits, virtual credit metering, and Ollama fallback (AI-001..012, MGR-002)."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .models import (
    BudgetExhaustedError,
    CredentialKind,
    ModelInferenceReceipt,
    ModelInferenceRequest,
    ModelInferenceResponse,
    ModelRoutingDecision,
    ProviderConfig,
    ProviderKind,
    ResourceBudgetPolicy,
    TaskPurpose,
    UnverifiedModelOutputError,
    mask_secret,
    sha256_text,
    validate_credential_not_consumer_quota,
)

HTTPTransportCallable = Callable[[str, Dict[str, str], Dict[str, Any], float], Dict[str, Any]]


class ProviderTransportError(RuntimeError):
    """Raised when an LLM HTTP connector cannot reach or parse an upstream provider endpoint."""


def default_urllib_transport(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    timeout_seconds: float,
) -> Dict[str, Any]:
    """Execute a bounded JSON POST request using Python standard library `urllib.request`."""
    encoded = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "Accept": "application/json", **headers}
    req = urllib.request.Request(url=url, data=encoded, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:512]
        raise ProviderTransportError(f"HTTP {exc.code} from {url}: {err_body}") from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, json.JSONDecodeError) as exc:
        raise ProviderTransportError(f"Transport failure calling {url}: {exc}") from exc


def _estimate_tokens(text: str) -> int:
    """Fallback token estimator (~4 chars/token) when provider omits explicit token usage."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _compose_system_prompt(request: ModelInferenceRequest) -> str:
    """Inject matched Company Brain skills into the employee's system prompt (SKL-002)."""
    parts = [request.system_prompt.strip()]
    if request.skill_guidance:
        skill_block = "\n".join(f"- {guide}" for guide in request.skill_guidance)
        parts.append(f"Applied Company Brain Skills ({', '.join(request.skill_ids)}):\n{skill_block}")
    if request.json_schema is not None:
        parts.append(
            "Respond ONLY with valid JSON conforming strictly to this JSON Schema:\n"
            + json.dumps(request.json_schema, separators=(",", ":"))
        )
    return "\n\n".join(parts)


class BaseLLMConnector(ABC):
    """Base contract for governed AGO LLM connectors (AI-001, AI-004)."""

    provider: ProviderKind

    def __init__(self, transport: Optional[HTTPTransportCallable] = None) -> None:
        self._transport: HTTPTransportCallable = transport or default_urllib_transport

    @abstractmethod
    def build_http_request(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any], bool]:
        """Return `(url, headers, payload, schema_constrained)`."""

    @abstractmethod
    def parse_http_response(self, raw_response: Dict[str, Any]) -> Tuple[str, int, int, str]:
        """Return `(content, prompt_tokens, completion_tokens, device_host)`."""

    def invoke(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, int, int, float, bool, str]:
        """Execute real connector call and return `(content, prompt_toks, comp_toks, latency_ms, schema_used, host)`."""
        url, headers, payload, schema_constrained = self.build_http_request(config, api_key, model, request)
        started = time.perf_counter()
        raw = self._transport(url, headers, payload, request.timeout_seconds)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)

        content, prompt_tokens, completion_tokens, device_host = self.parse_http_response(raw)
        if not isinstance(content, str) or not content.strip():
            raise UnverifiedModelOutputError(
                f"AI-004 violation: Connector '{self.provider.value}' returned empty or unverified output."
            )
        if prompt_tokens <= 0:
            prompt_tokens = _estimate_tokens(request.system_prompt + "\n" + request.user_prompt)
        if completion_tokens <= 0:
            completion_tokens = _estimate_tokens(content)
        return content, prompt_tokens, completion_tokens, latency_ms, schema_constrained, device_host


class OllamaConnector(BaseLLMConnector):
    """Local Ollama connector (AI-001, AI-005, AI-009, ACC-140)."""

    provider = ProviderKind.OLLAMA

    def build_http_request(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any], bool]:
        del api_key
        base = config.endpoint_url.rstrip("/")
        url = f"{base}/api/chat"
        payload: Dict[str, Any] = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": _compose_system_prompt(request)},
                {"role": "user", "content": request.user_prompt},
            ],
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_output_tokens,
            },
        }
        schema_used = False
        if request.json_schema is not None and config.supports_json_schema:
            payload["format"] = request.json_schema
            schema_used = True
        return url, {}, payload, schema_used

    def parse_http_response(self, raw_response: Dict[str, Any]) -> Tuple[str, int, int, str]:
        msg = raw_response.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else None
        if not content and isinstance(raw_response.get("response"), str):
            content = raw_response["response"]
        prompt_eval = int(raw_response.get("prompt_eval_count") or 0)
        eval_count = int(raw_response.get("eval_count") or 0)
        host = str(raw_response.get("device") or socket.gethostname() or "localhost-ollama")
        return str(content or ""), prompt_eval, eval_count, host


class OpenAIConnector(BaseLLMConnector):
    """OpenAI Chat Completions connector with native JSON Schema support (AI-001, AI-005)."""

    provider = ProviderKind.OPENAI

    def build_http_request(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any], bool]:
        if not api_key:
            raise ProviderTransportError("OpenAI API key is not configured.")
        url = f"{config.endpoint_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload: Dict[str, Any] = {
            "model": model,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "messages": [
                {"role": "system", "content": _compose_system_prompt(request)},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        schema_used = False
        if request.json_schema is not None and config.supports_json_schema:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "ago_code_candidate",
                    "strict": True,
                    "schema": request.json_schema,
                },
            }
            schema_used = True
        return url, headers, payload, schema_used

    def parse_http_response(self, raw_response: Dict[str, Any]) -> Tuple[str, int, int, str]:
        choices = raw_response.get("choices") or []
        first = choices[0] if choices else {}
        message = first.get("message") or {}
        usage = raw_response.get("usage") or {}
        return (
            str(message.get("content") or ""),
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            "api.openai.com",
        )


class GeminiConnector(BaseLLMConnector):
    """Google Gemini `generateContent` connector with structured `responseSchema` (AI-001, AI-005)."""

    provider = ProviderKind.GEMINI

    def build_http_request(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any], bool]:
        if not api_key:
            raise ProviderTransportError("Gemini API key is not configured.")
        safe_model = urllib.parse.quote(model, safe="-_.")
        url = f"{config.endpoint_url.rstrip('/')}/models/{safe_model}:generateContent"
        headers = {"x-goog-api-key": api_key}
        gen_cfg: Dict[str, Any] = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_output_tokens,
        }
        schema_used = False
        if request.json_schema is not None and config.supports_json_schema:
            gen_cfg["responseMimeType"] = "application/json"
            schema_used = True
        payload: Dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": _compose_system_prompt(request)}]},
            "contents": [{"role": "user", "parts": [{"text": request.user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        return url, headers, payload, schema_used

    def parse_http_response(self, raw_response: Dict[str, Any]) -> Tuple[str, int, int, str]:
        candidates = raw_response.get("candidates") or []
        first = candidates[0] if candidates else {}
        content_obj = first.get("content") or {}
        parts = content_obj.get("parts") or []
        text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
        usage = raw_response.get("usageMetadata") or {}
        return (
            text,
            int(usage.get("promptTokenCount") or 0),
            int(usage.get("candidatesTokenCount") or 0),
            "generativelanguage.googleapis.com",
        )


class ClaudeConnector(BaseLLMConnector):
    """Anthropic Claude Messages connector (AI-001)."""

    provider = ProviderKind.CLAUDE

    def build_http_request(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any], bool]:
        if not api_key:
            raise ProviderTransportError("Claude API key is not configured.")
        url = f"{config.endpoint_url.rstrip('/')}/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_output_tokens,
            "temperature": request.temperature,
            "system": _compose_system_prompt(request),
            "messages": [{"role": "user", "content": request.user_prompt}],
        }
        return url, headers, payload, False

    def parse_http_response(self, raw_response: Dict[str, Any]) -> Tuple[str, int, int, str]:
        blocks = raw_response.get("content") or []
        text = "".join(
            str(b.get("text") or "")
            for b in blocks
            if isinstance(b, dict) and b.get("type", "text") == "text"
        )
        usage = raw_response.get("usage") or {}
        return (
            text,
            int(usage.get("input_tokens") or 0),
            int(usage.get("output_tokens") or 0),
            "api.anthropic.com",
        )


class GroqConnector(BaseLLMConnector):
    """Groq OpenAI-compatible inference connector (AI-001)."""

    provider = ProviderKind.GROQ

    def build_http_request(
        self,
        config: ProviderConfig,
        api_key: Optional[str],
        model: str,
        request: ModelInferenceRequest,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any], bool]:
        if not api_key:
            raise ProviderTransportError("Groq API key is not configured.")
        url = f"{config.endpoint_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload: Dict[str, Any] = {
            "model": model,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "messages": [
                {"role": "system", "content": _compose_system_prompt(request)},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        schema_used = False
        if request.json_schema is not None and config.supports_json_schema:
            payload["response_format"] = {"type": "json_object"}
            schema_used = True
        return url, headers, payload, schema_used

    def parse_http_response(self, raw_response: Dict[str, Any]) -> Tuple[str, int, int, str]:
        choices = raw_response.get("choices") or []
        first = choices[0] if choices else {}
        message = first.get("message") or {}
        usage = raw_response.get("usage") or {}
        return (
            str(message.get("content") or ""),
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            "api.groq.com",
        )


class ProviderRegistry:
    """Governed multi-provider registry with monthly call limits, virtual credits, and Ollama fallback."""

    def __init__(
        self,
        transport: Optional[HTTPTransportCallable] = None,
        budget_policy: Optional[ResourceBudgetPolicy] = None,
    ) -> None:
        self._budget = budget_policy or ResourceBudgetPolicy()
        self._secrets: Dict[ProviderKind, str] = {}
        self._decisions: List[ModelRoutingDecision] = []
        self._receipts: List[ModelInferenceReceipt] = []
        self._founder_assistant_pin: Tuple[ProviderKind, str] = (
            ProviderKind.OLLAMA,
            os.environ.get("AGO_OLLAMA_DEFAULT_MODEL", "qwen2.5:3b"),
        )

        ollama_url = os.environ.get("AGO_OLLAMA_URL", "http://127.0.0.1:11434")
        ollama_default = os.environ.get("AGO_OLLAMA_DEFAULT_MODEL", "qwen2.5:3b")
        ollama_coder = os.environ.get("AGO_OLLAMA_CODING_MODEL", "qwen2.5-coder:3b")

        self._configs: Dict[ProviderKind, ProviderConfig] = {
            ProviderKind.OLLAMA: ProviderConfig(
                provider=ProviderKind.OLLAMA,
                enabled=True,
                default_model=ollama_default,
                coding_model=ollama_coder,
                qa_model=ollama_coder,
                endpoint_url=ollama_url,
                credential_kind=CredentialKind.LOCAL_RUNTIME,
                has_tested_key=True,
                supports_json_schema=True,
                is_local=True,
                monthly_call_limit=100000,
                virtual_credit_rate_per_1k_tokens=0.1,
            ),
            ProviderKind.OPENAI: ProviderConfig(
                provider=ProviderKind.OPENAI,
                enabled=False,
                default_model="gpt-4o-mini",
                coding_model="gpt-4o",
                qa_model="gpt-4o",
                endpoint_url="https://api.openai.com/v1",
                supports_json_schema=True,
                monthly_call_limit=250,
                virtual_credit_rate_per_1k_tokens=2.5,
            ),
            ProviderKind.GEMINI: ProviderConfig(
                provider=ProviderKind.GEMINI,
                enabled=False,
                default_model="gemini-2.5-flash",
                coding_model="gemini-2.5-pro",
                qa_model="gemini-2.5-pro",
                endpoint_url="https://generativelanguage.googleapis.com/v1beta",
                supports_json_schema=True,
                monthly_call_limit=300,
                virtual_credit_rate_per_1k_tokens=1.5,
            ),
            ProviderKind.CLAUDE: ProviderConfig(
                provider=ProviderKind.CLAUDE,
                enabled=False,
                default_model="claude-3-5-haiku-latest",
                coding_model="claude-3-7-sonnet-latest",
                qa_model="claude-3-7-sonnet-latest",
                endpoint_url="https://api.anthropic.com/v1",
                supports_json_schema=False,
                monthly_call_limit=200,
                virtual_credit_rate_per_1k_tokens=3.0,
            ),
            ProviderKind.GROQ: ProviderConfig(
                provider=ProviderKind.GROQ,
                enabled=False,
                default_model="llama-3.3-70b-versatile",
                coding_model="llama-3.3-70b-versatile",
                qa_model="llama-3.3-70b-versatile",
                endpoint_url="https://api.groq.com/openai/v1",
                supports_json_schema=True,
                monthly_call_limit=400,
                virtual_credit_rate_per_1k_tokens=0.8,
            ),
        }

        self._connectors: Dict[ProviderKind, BaseLLMConnector] = {
            ProviderKind.OLLAMA: OllamaConnector(transport=transport),
            ProviderKind.OPENAI: OpenAIConnector(transport=transport),
            ProviderKind.GEMINI: GeminiConnector(transport=transport),
            ProviderKind.CLAUDE: ClaudeConnector(transport=transport),
            ProviderKind.GROQ: GroqConnector(transport=transport),
        }

    @property
    def budget(self) -> ResourceBudgetPolicy:
        return self._budget

    def set_transport(self, transport: HTTPTransportCallable) -> None:
        """Replace transport across all connectors (used for deterministic tests and sandbox verification)."""
        for connector in self._connectors.values():
            connector._transport = transport  # noqa: SLF001

    def list_providers(self) -> List[ProviderConfig]:
        """Return safe provider configurations with secrets masked (ACC-10, ACC-156)."""
        self._rollover_billing_months()
        return [cfg.model_copy(deep=True) for cfg in self._configs.values()]

    def get_provider(self, provider: ProviderKind) -> ProviderConfig:
        self._rollover_billing_months()
        return self._configs[provider].model_copy(deep=True)

    def list_decisions(self, limit: int = 100) -> List[ModelRoutingDecision]:
        return list(self._decisions[-limit:])

    def list_receipts(self, limit: int = 100) -> List[ModelInferenceReceipt]:
        return list(self._receipts[-limit:])

    def configure_founder_assistant_model(self, provider: ProviderKind, model: str) -> Dict[str, str]:
        """Pin the dedicated Founder Assistant model under Founder-only control (MGR-004)."""
        self._founder_assistant_pin = (provider, model)
        return {"provider": provider.value, "model": model}

    def configure_provider(
        self,
        provider: ProviderKind,
        *,
        api_key: Optional[str] = None,
        credential_kind: CredentialKind = CredentialKind.API_KEY,
        enabled: Optional[bool] = None,
        default_model: Optional[str] = None,
        coding_model: Optional[str] = None,
        qa_model: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        monthly_call_limit: Optional[int] = None,
        supports_json_schema: Optional[bool] = None,
        mark_key_tested: bool = False,
    ) -> ProviderConfig:
        """Configure a provider key, limits, and models while enforcing AI-002 consumer-quota rejection."""
        validate_credential_not_consumer_quota(credential_kind, api_key)
        cfg = self._configs[provider]

        if api_key is not None and not cfg.is_local:
            cleaned = api_key.strip()
            if not cleaned:
                raise ValueError("API key cannot be blank.")
            self._secrets[provider] = cleaned
            cfg.api_key_masked = mask_secret(cleaned)
            cfg.credential_kind = credential_kind
            cfg.has_tested_key = mark_key_tested
            if enabled is None:
                cfg.enabled = True

        if enabled is not None:
            cfg.enabled = enabled
        if default_model:
            cfg.default_model = default_model
        if coding_model:
            cfg.coding_model = coding_model
        if qa_model:
            cfg.qa_model = qa_model
        if endpoint_url:
            cfg.endpoint_url = endpoint_url
        if monthly_call_limit is not None:
            cfg.monthly_call_limit = max(0, monthly_call_limit)
        if supports_json_schema is not None:
            cfg.supports_json_schema = supports_json_schema
        if mark_key_tested:
            cfg.has_tested_key = True

        return cfg.model_copy(deep=True)

    def record_proved_outcome(self, provider: ProviderKind, purpose: TaskPurpose, passed: bool) -> None:
        """Track which connected models actually pass code or QA gates (MGR-002)."""
        if not passed:
            return
        cfg = self._configs[provider]
        if purpose in (TaskPurpose.CODE_AUTHORING, TaskPurpose.CODE_REPAIR):
            cfg.proved_code_pass_count += 1
        elif purpose == TaskPurpose.QA_REVIEW:
            cfg.proved_qa_pass_count += 1

    def _rollover_billing_months(self) -> None:
        current_month = datetime.now(timezone.utc).strftime("%Y-%m")
        for cfg in self._configs.values():
            if cfg.billing_month != current_month:
                cfg.billing_month = current_month
                cfg.calls_used_this_month = 0

    def _select_model_for_purpose(self, cfg: ProviderConfig, purpose: TaskPurpose) -> str:
        if purpose in (TaskPurpose.CODE_AUTHORING, TaskPurpose.CODE_REPAIR) and cfg.coding_model:
            return cfg.coding_model
        if purpose == TaskPurpose.QA_REVIEW and cfg.qa_model:
            return cfg.qa_model
        return cfg.default_model

    def _is_cloud_provider_usable(self, cfg: ProviderConfig) -> Tuple[bool, Optional[str]]:
        if not cfg.enabled:
            return False, f"{cfg.provider.value} is disabled"
        if not cfg.is_local and (cfg.provider not in self._secrets or not cfg.has_tested_key):
            return False, f"{cfg.provider.value} lacks a tested API key"
        if cfg.calls_used_this_month >= cfg.monthly_call_limit:
            return False, f"{cfg.provider.value} reached monthly limit ({cfg.monthly_call_limit})"
        return True, None

    def route_request(self, request: ModelInferenceRequest) -> ModelRoutingDecision:
        """Workforce Manager smart model routing by task complexity, proved pass history, and monthly limits (MGR-002)."""
        self._rollover_billing_months()

        if request.purpose == TaskPurpose.FOUNDER_ASSISTANT:
            pin_provider, pin_model = self._founder_assistant_pin
            decision = ModelRoutingDecision(
                tenant_id=request.tenant_id,
                project_id=request.project_id,
                task_id=request.task_id,
                employee_id=request.employee_id,
                purpose=request.purpose,
                chosen_provider=pin_provider,
                chosen_model=pin_model,
                reason="MGR-004: Dedicated Founder Assistant model pinned exclusively by the Founder.",
            )
            self._decisions.append(decision)
            return decision

        if request.preferred_provider is not None:
            pref_cfg = self._configs[request.preferred_provider]
            if pref_cfg.is_local:
                usable, reason = (pref_cfg.enabled, "ollama is disabled")
            else:
                usable, reason = self._is_cloud_provider_usable(pref_cfg)

            if usable:
                chosen_model = request.preferred_model or self._select_model_for_purpose(pref_cfg, request.purpose)
                decision = ModelRoutingDecision(
                    tenant_id=request.tenant_id,
                    project_id=request.project_id,
                    task_id=request.task_id,
                    employee_id=request.employee_id,
                    purpose=request.purpose,
                    chosen_provider=pref_cfg.provider,
                    chosen_model=chosen_model,
                    reason=f"Explicitly authorized provider '{pref_cfg.provider.value}' within monthly limit.",
                )
                self._decisions.append(decision)
                return decision

            if request.allow_ollama_fallback:
                ollama_cfg = self._configs[ProviderKind.OLLAMA]
                fallback_model = self._select_model_for_purpose(ollama_cfg, request.purpose)
                decision = ModelRoutingDecision(
                    tenant_id=request.tenant_id,
                    project_id=request.project_id,
                    task_id=request.task_id,
                    employee_id=request.employee_id,
                    purpose=request.purpose,
                    chosen_provider=ProviderKind.OLLAMA,
                    chosen_model=fallback_model,
                    fallback_applied=True,
                    fallback_reason=reason,
                    reason=f"Automatic Ollama fallback because {reason}.",
                )
                self._decisions.append(decision)
                return decision
            raise BudgetExhaustedError(f"Preferred provider '{request.preferred_provider.value}' unavailable: {reason}")

        strong_work = request.purpose in (
            TaskPurpose.CODE_AUTHORING,
            TaskPurpose.CODE_REPAIR,
            TaskPurpose.QA_REVIEW,
            TaskPurpose.ARCHITECTURE_PLAN,
        )
        if strong_work:
            cloud_candidates: List[ProviderConfig] = []
            for kind in (ProviderKind.CLAUDE, ProviderKind.OPENAI, ProviderKind.GEMINI, ProviderKind.GROQ):
                cfg = self._configs[kind]
                usable, _ = self._is_cloud_provider_usable(cfg)
                if usable:
                    cloud_candidates.append(cfg)
            if cloud_candidates:
                cloud_candidates.sort(
                    key=lambda c: (
                        c.proved_code_pass_count + c.proved_qa_pass_count,
                        c.monthly_call_limit - c.calls_used_this_month,
                    ),
                    reverse=True,
                )
                best = cloud_candidates[0]
                chosen_model = request.preferred_model or self._select_model_for_purpose(best, request.purpose)
                decision = ModelRoutingDecision(
                    tenant_id=request.tenant_id,
                    project_id=request.project_id,
                    task_id=request.task_id,
                    employee_id=request.employee_id,
                    purpose=request.purpose,
                    chosen_provider=best.provider,
                    chosen_model=chosen_model,
                    reason=(
                        f"Workforce Manager selected strong model '{chosen_model}' ({best.provider.value}) "
                        f"for {request.purpose.value} (proved passes={best.proved_code_pass_count + best.proved_qa_pass_count})."
                    ),
                )
                self._decisions.append(decision)
                return decision

        ollama_cfg = self._configs[ProviderKind.OLLAMA]
        chosen_model = request.preferred_model or self._select_model_for_purpose(ollama_cfg, request.purpose)
        decision = ModelRoutingDecision(
            tenant_id=request.tenant_id,
            project_id=request.project_id,
            task_id=request.task_id,
            employee_id=request.employee_id,
            purpose=request.purpose,
            chosen_provider=ProviderKind.OLLAMA,
            chosen_model=chosen_model,
            reason=f"Workforce Manager routed {request.purpose.value} to local Ollama model '{chosen_model}'.",
        )
        self._decisions.append(decision)
        return decision

    def execute(self, request: ModelInferenceRequest) -> ModelInferenceResponse:
        """Execute a governed inference call with budget gates, monthly limits, fallback, and receipt capture."""
        est_prompt_tokens = _estimate_tokens(request.system_prompt + "\n" + request.user_prompt)
        if est_prompt_tokens > self._budget.max_context_tokens:
            raise BudgetExhaustedError(
                f"AI-008 ceiling exceeded: prompt tokens ({est_prompt_tokens}) > max_context_tokens ({self._budget.max_context_tokens})."
            )
        if request.max_output_tokens > self._budget.max_output_tokens:
            raise BudgetExhaustedError(
                f"AI-008 ceiling exceeded: requested max_output_tokens ({request.max_output_tokens}) > policy ({self._budget.max_output_tokens})."
            )
        if request.timeout_seconds > self._budget.timeout_seconds:
            raise BudgetExhaustedError(
                f"AI-008 ceiling exceeded: requested timeout ({request.timeout_seconds}s) > policy ({self._budget.timeout_seconds}s)."
            )
        if self._budget.remaining_virtual_credits <= 0:
            raise BudgetExhaustedError("AI-008 ceiling exceeded: tenant virtual AI credits exhausted.")

        decision = self.route_request(request)
        chosen_provider = decision.chosen_provider
        chosen_model = decision.chosen_model
        cfg = self._configs[chosen_provider]
        connector = self._connectors[chosen_provider]
        api_key = self._secrets.get(chosen_provider)
        fallback_from: Optional[ProviderKind] = (
            request.preferred_provider if decision.fallback_applied else None
        )

        try:
            content, prompt_toks, comp_toks, latency_ms, schema_used, host = connector.invoke(
                cfg, api_key, chosen_model, request
            )
        except ProviderTransportError as exc:
            if chosen_provider != ProviderKind.OLLAMA and request.allow_ollama_fallback:
                fallback_from = chosen_provider
                chosen_provider = ProviderKind.OLLAMA
                cfg = self._configs[ProviderKind.OLLAMA]
                chosen_model = self._select_model_for_purpose(cfg, request.purpose)
                connector = self._connectors[ProviderKind.OLLAMA]
                decision.fallback_applied = True
                decision.fallback_reason = str(exc)
                decision.chosen_provider = ProviderKind.OLLAMA
                decision.chosen_model = chosen_model
                content, prompt_toks, comp_toks, latency_ms, schema_used, host = connector.invoke(
                    cfg, None, chosen_model, request
                )
            else:
                raise

        total_tokens = prompt_toks + comp_toks
        credits_charged = round((total_tokens / 1000.0) * cfg.virtual_credit_rate_per_1k_tokens, 6)
        if self._budget.virtual_credits_used + credits_charged > self._budget.virtual_credit_limit:
            raise BudgetExhaustedError(
                f"AI-008 ceiling exceeded: call requires {credits_charged} virtual credits, "
                f"only {self._budget.remaining_virtual_credits:.4f} remain."
            )

        cfg.calls_used_this_month += 1
        cfg.virtual_credits_spent = round(cfg.virtual_credits_spent + credits_charged, 6)
        self._budget.virtual_credits_used = round(self._budget.virtual_credits_used + credits_charged, 6)

        receipt = ModelInferenceReceipt(
            request_id=request.request_id,
            tenant_id=request.tenant_id,
            project_id=request.project_id,
            task_id=request.task_id,
            employee_id=request.employee_id,
            role=request.role,
            purpose=request.purpose,
            provider=chosen_provider,
            model=chosen_model,
            is_local_inference=cfg.is_local,
            device_host=host,
            skill_ids_used=list(request.skill_ids),
            schema_constrained=schema_used,
            prompt_sha256=sha256_text(request.system_prompt + "\n" + request.user_prompt),
            output_sha256=sha256_text(content),
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            virtual_credits_charged=credits_charged,
            fallback_from=fallback_from,
            routing_decision_id=decision.decision_id,
        )
        self._receipts.append(receipt)
        return ModelInferenceResponse(content=content, receipt=receipt, routing_decision=decision)

    def test_provider_connection(
        self,
        provider: ProviderKind,
        *,
        tenant_id: str = "default-tenant",
        founder_id: str = "founder-01",
    ) -> ModelInferenceReceipt:
        """Verify a configured provider key with a live probe and mark `has_tested_key=True` on success."""
        cfg = self._configs[provider]
        if not cfg.is_local and provider not in self._secrets:
            raise ProviderTransportError(f"Provider '{provider.value}' has no configured API key to test.")

        prev_tested = cfg.has_tested_key
        prev_enabled = cfg.enabled
        cfg.has_tested_key = True
        cfg.enabled = True
        probe = ModelInferenceRequest(
            tenant_id=tenant_id,
            employee_id=founder_id,
            role="FOUNDER",
            purpose=TaskPurpose.GENERAL_REASONING,
            system_prompt="You are an AGO connectivity verification probe.",
            user_prompt="Reply with READY.",
            preferred_provider=provider,
            max_output_tokens=64,
            timeout_seconds=15.0,
            allow_ollama_fallback=False,
        )
        try:
            res = self.execute(probe)
            cfg.has_tested_key = True
            return res.receipt
        except Exception:
            cfg.has_tested_key = prev_tested
            cfg.enabled = prev_enabled
            raise
