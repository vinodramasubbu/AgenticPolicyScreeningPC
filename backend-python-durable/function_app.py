import io
import inspect
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict

import azure.durable_functions as df
import azure.functions as func
from agent_framework.azure import AgentFunctionApp, AzureAIClient
from azure.ai.projects import AIProjectClient as SyncAIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from pypdf import PdfReader

load_dotenv(override=False)


def _apply_durable_non_stream_workaround() -> None:
    """Force durable agent entities to run non-streaming due SDK response parsing bug.

    The current durabletask entity implementation attempts run(stream=True) first, and
    some Foundry responses return dict-based chunks that trigger AttributeError on
    event.response.id parsing in the stream path.
    """
    enabled = os.getenv("DURABLE_AGENT_NON_STREAM_WORKAROUND", "true").strip().lower() in {"1", "true", "yes", "on"}
    if not enabled:
        return

    try:
        from agent_framework_durabletask._entities import AgentEntity
    except Exception:
        return

    if getattr(AgentEntity, "_pc_non_stream_workaround_applied", False):
        return

    async def _invoke_agent_no_stream(self, run_kwargs: dict[str, Any], correlation_id: str, thread_id: str, request_message: str):
        callback_context = None
        if self.callback is not None:
            callback_context = self._build_callback_context(
                correlation_id=correlation_id,
                thread_id=thread_id,
                request_message=request_message,
            )

        try:
            agent_run_response = self.agent.run(**run_kwargs)
            if inspect.isawaitable(agent_run_response):
                agent_run_response = await agent_run_response
        except Exception as exc:
            # Return a typed error response so durable orchestration can continue and
            # deterministic fallback logic can take over cleanly.
            from agent_framework import AgentResponse, Content, Message

            error_message = Message(
                role="assistant",
                contents=[
                    Content.from_error(
                        message=f"agent_run_failed:{type(exc).__name__}",
                        error_code=type(exc).__name__,
                    )
                ],
            )
            agent_run_response = AgentResponse(
                messages=[error_message],
                created_at=datetime.now(tz=timezone.utc).isoformat(),
            )

        await self._notify_final_response(agent_run_response, callback_context)
        return agent_run_response

    AgentEntity._invoke_agent = _invoke_agent_no_stream
    AgentEntity._pc_non_stream_workaround_applied = True


_apply_durable_non_stream_workaround()

ALLOWED_STATE_CODES = {
    "AZ",
    "CA",
    "CO",
    "FL",
    "GA",
    "IL",
    "MD",
    "NC",
    "NJ",
    "NV",
    "NY",
    "OH",
    "PA",
    "SC",
    "TX",
    "VA",
    "WA",
}
ALLOWED_LOB = {"homeowners", "personal_auto", "commercial_property"}
ALLOWED_OCCUPANCY = {"owner_occupied", "tenant_occupied", "vacant", "commercial"}
ALLOWED_CONSTRUCTION = {"frame", "masonry", "steel", "mixed"}
ALLOWED_CREDIT_BANDS = {"excellent", "good", "fair", "poor"}
ALLOWED_DECISIONS = {"approve", "reject", "request_more_info"}

FOUNDRY_PROJECT_ENDPOINT = os.getenv("FOUNDRY_PROJECT_ENDPOINT")
FOUNDRY_MODEL_DEPLOYMENT_NAME = os.getenv("FOUNDRY_MODEL_DEPLOYMENT_NAME")
FOUNDRY_PDF_MODEL_DEPLOYMENT_NAME = os.getenv("FOUNDRY_PDF_MODEL_DEPLOYMENT_NAME") or FOUNDRY_MODEL_DEPLOYMENT_NAME
FOUNDRY_CASE_QA_MODEL_DEPLOYMENT_NAME = os.getenv("FOUNDRY_CASE_QA_MODEL_DEPLOYMENT_NAME") or "gpt-5.4"
FOUNDATION_READY = bool(FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL_DEPLOYMENT_NAME)

# Resolve existing agent versions from Foundry once at startup using the sync client.
# AzureAIClient skips all HTTP lookups at runtime when agent_version is pre-set,
# which avoids a gzip-decode bug in azure-core when using the async pipeline.
_FOUNDRY_AGENT_VERSIONS: Dict[str, str] = {}
if FOUNDATION_READY:
    try:
        _sync_project_client = SyncAIProjectClient(
            endpoint=FOUNDRY_PROJECT_ENDPOINT,
            credential=DefaultAzureCredential(),
        )
        for _a in _sync_project_client.agents.list():
            _name = getattr(_a, "name", None)
            _ver = None
            if hasattr(_a, "versions") and _a.versions:
                _latest = getattr(_a.versions, "latest", None)
                _ver = str(getattr(_latest, "version", None)) if _latest else None
            if _name and _ver:
                _FOUNDRY_AGENT_VERSIONS[_name] = _ver
    except Exception as _e:
        print(f"[WARN] Could not pre-fetch Foundry agent versions: {_e}")


def _create_foundry_agent(name: str, instructions: str, model_deployment_name: str | None = None):
    if not FOUNDATION_READY:
        return None

    deployment = model_deployment_name or FOUNDRY_MODEL_DEPLOYMENT_NAME
    if not deployment:
        return None

    # Pass agent_version so AzureAIClient bypasses all HTTP agent-lookup calls at runtime.
    # This avoids a gzip-decode bug in azure-core's telemetry policy.
    agent_version = _FOUNDRY_AGENT_VERSIONS.get(name)
    client = AzureAIClient(
        project_endpoint=FOUNDRY_PROJECT_ENDPOINT,
        model_deployment_name=deployment,
        credential=DefaultAzureCredential(),
        agent_version=agent_version,
    )
    return client.as_agent(name=name, instructions=instructions)


EXPOSURE_AGENT = _create_foundry_agent(
    "ExposureAssessmentAgent",
    (
        "Assess P&C property exposure and peril risk based on construction type, protection class, coastal proximity, and occupancy. "
        "Output ONLY valid JSON: {exposureScore: 0-100 number, exposureBand: 'low'|'medium'|'high' string, perilHighlights: [string array], summary: string}. "
        "No markdown, no explanations, JSON only."
    ),
)
LOSS_AGENT = _create_foundry_agent(
    "LossHistoryAssessmentAgent",
    (
        "Evaluate 5-year loss history: incident count and dollar severity. Assign score 0-100 and band. "
        "Output ONLY valid JSON: {lossScore: 0-100 number, severityBand: 'low'|'medium'|'high' string, evidence: [string array], summary: string}. "
        "JSON only, no markdown."
    ),
)
FRAUD_SIU_AGENT = _create_foundry_agent(
    "FraudSiuTriageAgent",
    (
        "Triage fraud/SIU risk: detect open SIU cases, policy cancellations, limit-to-loss mismatches. "
        "Output ONLY valid JSON: {siuScore: 0-100 number, referral: boolean, flags: [string array], summary: string}. "
        "JSON only."
    ),
)
COVERAGE_AGENT = _create_foundry_agent(
    "CoverageAdequacyReviewAgent",
    (
        "Review coverage limits, deductibles, endorsements, exclusions. Check adequacy vs replacement cost. "
        "Output ONLY valid JSON: {adequacyGrade: 'adequate'|'underinsured'|'overinsured' string, suggestedLimit: number or null, "
        "suggestedDeductible: number or null, endorsements: [string array], exclusions: [string array], summary: string}. "
        "JSON only."
    ),
)
REGULATORY_AGENT = _create_foundry_agent(
    "RegulatoryEligibilityAgent",
    (
        "Validate state/product eligibility rules for P&C. Check LOB-state combinations, allowed coverage types. "
        "Output ONLY valid JSON: {eligibility: 'eligible'|'refer'|'decline' string, reasonCodes: [string array], summary: string}. "
        "JSON only."
    ),
)
AGGREGATION_AGENT = _create_foundry_agent(
    "PCAggregationDecisionAgent",
    (
        "Synthesize all 5 screening assessments into one underwriting recommendation. "
        "Weight exposure, loss, fraud, coverage, and regulatory signals into a composite decision. "
        "Output ONLY valid JSON: {eligibilityDecision: 'eligible'|'refer'|'decline' string, compositeScore: 0-100 number, "
        "reasonCodes: [string array], evidence: [string array], suggestedAdjustments: {limit: number|null, deductible: number|null, "
        "endorsements: [string], exclusions: [string]}, pricingIndication: {basePremium: number, riskMultiplier: number, indicatedPremium: number}, "
        "summary: string}. JSON only."
    ),
)
PDF_EXTRACTION_AGENT = _create_foundry_agent(
    "PCPdfIntakeParserAgent",
    (
        "You are an expert P&C insurance document parser. Extract intake data from any document format — "
        "ACORD forms, broker submissions, agency applications, carrier quote sheets, handwritten scans, or free-form letters. "
        "Fields in the document may use different names, abbreviations, or layouts. Use your domain knowledge to map them. "
        "Examples: 'Insured Name' or 'Named Insured' → applicantName, 'LOB' or 'Type of Policy' → lineOfBusiness, "
        "'Dwelling Coverage' or 'Coverage A' → requestedLimit, 'AOP Deductible' → deductible, "
        "'Year of Construction' → yearBuilt, 'Living Area' or 'Heated Sq Ft' → squareFeet, "
        "'PPC' or 'Fire Protection' → protectionClass, 'Miles from Coast' or 'Coastal Distance' → distanceToCoastMiles, "
        "'Claims History' or 'Loss Runs' → priorLossCount5y/priorLossAmount5y, "
        "'Credit Score Tier' or 'Insurance Score' → creditBand (map to excellent/good/fair/poor). "
        "For lineOfBusiness, map to exactly one of: homeowners, personal_auto, commercial_property. "
        "For occupancyType, map to: owner_occupied, tenant_occupied, vacant, commercial. "
        "For constructionType, map to: frame, masonry, steel, mixed. "
        "If a field is genuinely not present, return null. Never invent values. "
        "Output ONLY valid JSON: {applicantName, lineOfBusiness, state, propertyAddress, occupancyType, constructionType, "
        "yearBuilt, squareFeet, protectionClass, distanceToCoastMiles, priorLossCount5y, priorLossAmount5y, requestedLimit, deductible, creditBand, "
        "endorsementsRequested, exclusionsDeclared, replacementCostEstimate, businessType, vehicleYear, driverAge, "
        "hasPriorPolicyCancellation, hasOpenSiuCase}. JSON only, no markdown."
    ),
    model_deployment_name=FOUNDRY_PDF_MODEL_DEPLOYMENT_NAME,
)
CASE_QA_AGENT = _create_foundry_agent(
    "PCCaseGroundingAgent",
    (
        "Answer questions about an insurance underwriting case. Ground your answer ONLY in provided aiRecommendation and coverage/pricing context. "
        "Never invent facts. Explain reasoning using evidence from recommendation data. "
        "Output ONLY valid JSON: {answer: string, evidenceFields: [string array], reasonCodes: [string array]}. JSON only."
    ),
    model_deployment_name=FOUNDRY_CASE_QA_MODEL_DEPLOYMENT_NAME,
)

REGISTERED_AGENTS = [
    agent
    for agent in [EXPOSURE_AGENT, LOSS_AGENT, FRAUD_SIU_AGENT, COVERAGE_AGENT, REGULATORY_AGENT, AGGREGATION_AGENT, PDF_EXTRACTION_AGENT, CASE_QA_AGENT]
    if agent is not None
]

app = AgentFunctionApp(
    agents=REGISTERED_AGENTS,
    http_auth_level=func.AuthLevel.ANONYMOUS,
    enable_http_endpoints=False,
)



def _parse_maybe_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _split_csv(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [s.strip() for s in value.split(",") if s.strip()]
    return []


def _normalize_pc_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    normalized = dict(payload)
    normalized["state"] = str(payload.get("state", "")).strip().upper()
    normalized["lineOfBusiness"] = str(payload.get("lineOfBusiness", "")).strip().lower()
    normalized["occupancyType"] = str(payload.get("occupancyType", "")).strip().lower()
    normalized["constructionType"] = str(payload.get("constructionType", "")).strip().lower()
    normalized["creditBand"] = str(payload.get("creditBand", "")).strip().lower()
    normalized["endorsementsRequested"] = _split_csv(payload.get("endorsementsRequested"))
    normalized["exclusionsDeclared"] = _split_csv(payload.get("exclusionsDeclared"))
    normalized["hasPriorPolicyCancellation"] = bool(payload.get("hasPriorPolicyCancellation", False))
    normalized["hasOpenSiuCase"] = bool(payload.get("hasOpenSiuCase", False))
    return normalized


def _validate_pc_payload(payload: Dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    required_fields = [
        "applicantName",
        "lineOfBusiness",
        "state",
        "propertyAddress",
        "occupancyType",
        "constructionType",
        "yearBuilt",
        "squareFeet",
        "protectionClass",
        "distanceToCoastMiles",
        "priorLossCount5y",
        "priorLossAmount5y",
        "requestedLimit",
        "deductible",
        "creditBand",
    ]

    missing = [field for field in required_fields if payload.get(field) in {None, ""}]
    if missing:
        errors.append(f"Missing required fields: {', '.join(missing)}")
        return errors, warnings

    line_of_business = str(payload.get("lineOfBusiness", "")).strip().lower()
    state = str(payload.get("state", "")).strip().upper()
    occupancy = str(payload.get("occupancyType", "")).strip().lower()
    construction = str(payload.get("constructionType", "")).strip().lower()
    credit_band = str(payload.get("creditBand", "")).strip().lower()

    year_built = _to_int(payload.get("yearBuilt"))
    square_feet = _to_int(payload.get("squareFeet"))
    protection_class = _to_int(payload.get("protectionClass"))
    distance_to_coast = _to_float(payload.get("distanceToCoastMiles"))
    prior_loss_count = _to_int(payload.get("priorLossCount5y"))
    prior_loss_amount = _to_float(payload.get("priorLossAmount5y"))
    requested_limit = _to_float(payload.get("requestedLimit"))
    deductible = _to_float(payload.get("deductible"))

    if line_of_business not in ALLOWED_LOB:
        errors.append("lineOfBusiness must be one of: homeowners, personal_auto, commercial_property")
    if state not in ALLOWED_STATE_CODES:
        errors.append(f"state must be one of: {', '.join(sorted(ALLOWED_STATE_CODES))}")
    if occupancy not in ALLOWED_OCCUPANCY:
        errors.append("occupancyType must be one of: owner_occupied, tenant_occupied, vacant, commercial")
    if construction not in ALLOWED_CONSTRUCTION:
        errors.append("constructionType must be one of: frame, masonry, steel, mixed")
    if credit_band not in ALLOWED_CREDIT_BANDS:
        errors.append("creditBand must be one of: excellent, good, fair, poor")

    current_year = datetime.now(timezone.utc).year
    if year_built is None or year_built < 1850 or year_built > current_year:
        errors.append("yearBuilt must be a valid year between 1850 and current year")
    if square_feet is None or square_feet < 300 or square_feet > 200000:
        errors.append("squareFeet must be between 300 and 200000")
    if protection_class is None or protection_class < 1 or protection_class > 10:
        errors.append("protectionClass must be between 1 and 10")
    if distance_to_coast is None or distance_to_coast < 0 or distance_to_coast > 2000:
        errors.append("distanceToCoastMiles must be between 0 and 2000")
    if prior_loss_count is None or prior_loss_count < 0 or prior_loss_count > 50:
        errors.append("priorLossCount5y must be between 0 and 50")
    if prior_loss_amount is None or prior_loss_amount < 0 or prior_loss_amount > 10000000:
        errors.append("priorLossAmount5y must be between 0 and 10000000")
    if requested_limit is None or requested_limit < 25000 or requested_limit > 50000000:
        errors.append("requestedLimit must be between 25000 and 50000000")
    if deductible is None or deductible < 250 or deductible > 500000:
        errors.append("deductible must be between 250 and 500000")

    if requested_limit and deductible and requested_limit > 0:
        deductible_pct = deductible / requested_limit
        if deductible_pct < 0.002:
            warnings.append("deductible_ratio_very_low")
        if deductible_pct > 0.15:
            warnings.append("deductible_ratio_very_high")

    if distance_to_coast and distance_to_coast < 10:
        warnings.append("coastal_exposure_high")

    if line_of_business == "personal_auto":
        if payload.get("vehicleYear") in {None, ""}:
            errors.append("vehicleYear is required for personal_auto")
        if payload.get("driverAge") in {None, ""}:
            errors.append("driverAge is required for personal_auto")

    if line_of_business == "commercial_property" and payload.get("businessType") in {None, ""}:
        errors.append("businessType is required for commercial_property")

    return errors, warnings


def _extract_text_from_pdf(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: list[str] = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages).strip()


def _try_json_from_text(text: str) -> Dict[str, Any] | None:
    try:
        if "```json" in text:
            content = text.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "{" in text and "}" in text:
            content = text[text.index("{") : text.rindex("}") + 1]
        else:
            content = text
        parsed = json.loads(content)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, json.JSONDecodeError):
        return None


def _extract_agent_text(response: Any) -> str:
    if response is None:
        return ""
    if isinstance(response, str):
        return response
    # AgentResponse from agent_framework SDK: messages[-1].contents[-1].text
    if hasattr(response, "messages") and isinstance(response.messages, list):
        for msg in reversed(response.messages):
            if getattr(msg, "role", None) == "error":
                continue
            # Try contents list (agent_framework Content objects)
            if hasattr(msg, "contents") and isinstance(msg.contents, list):
                for content in reversed(msg.contents):
                    for attr in ("text", "value"):
                        val = getattr(content, attr, None)
                        if isinstance(val, str) and val.strip():
                            return val
            # Try direct text on message
            for attr in ("text", "content", "value"):
                val = getattr(msg, attr, None)
                if isinstance(val, str) and val.strip():
                    return val
    # Attribute-based access
    for attr in ("text", "response", "content", "output"):
        val = getattr(response, attr, None)
        if isinstance(val, str) and val.strip():
            return val
    # Dict-based access
    if isinstance(response, dict):
        for key in ("text", "response", "output", "final_response", "content"):
            if isinstance(response.get(key), str):
                return response[key]
        structured = response.get("structured_response")
        if isinstance(structured, dict):
            return json.dumps(structured)
    return str(response)


async def _run_foundry_json_agent(agent_name: str, prompt: str) -> Dict[str, Any] | None:
    """Run a registered LLM agent via Foundry and extract JSON response."""
    agent_map = {
        "PCPdfIntakeParserAgent": PDF_EXTRACTION_AGENT,
        "PCCaseGroundingAgent": CASE_QA_AGENT,
    }
    
    agent = agent_map.get(agent_name)
    if agent is None:
        return None

    try:
        response = await agent.run(messages=prompt)
        text = _extract_agent_text(response)
        return _try_json_from_text(text)
    except Exception:
        return None


def _extract_agent_json_from_orchestration_result(result: Any) -> Dict[str, Any] | None:
    try:
        # Check structured_response as attribute (AgentResponse) or dict key
        structured = getattr(result, "structured_response", None)
        if not isinstance(structured, dict) and isinstance(result, dict):
            structured = result.get("structured_response")
        if isinstance(structured, dict) and structured:
            return structured
        text = _extract_agent_text(result)
        if not text or text.startswith("agent_run_failed:"):
            return None
        return _try_json_from_text(text)
    except Exception:
        return None


def _fallback_exposure(intake: Dict[str, Any]) -> Dict[str, Any]:
    """Structural schema stub only. LLM agent is the sole decision-maker."""
    return {
        "agent": "ExposureAssessmentAgent",
        "exposureScore": None,
        "exposureBand": "pending",
        "perilHighlights": [],
        "summary": "Awaiting LLM exposure assessment.",
    }


def _fallback_loss(intake: Dict[str, Any]) -> Dict[str, Any]:
    """Structural schema stub only. LLM agent is the sole decision-maker."""
    return {
        "agent": "LossHistoryAssessmentAgent",
        "lossScore": None,
        "severityBand": "pending",
        "evidence": [],
        "summary": "Awaiting LLM loss history assessment.",
    }


def _fallback_fraud(intake: Dict[str, Any]) -> Dict[str, Any]:
    """Structural schema stub only. LLM agent is the sole decision-maker."""
    return {
        "agent": "FraudSiuTriageAgent",
        "siuScore": None,
        "referral": None,
        "flags": [],
        "summary": "Awaiting LLM SIU triage.",
    }


def _fallback_coverage(intake: Dict[str, Any]) -> Dict[str, Any]:
    """Structural schema stub only. LLM agent is the sole decision-maker."""
    return {
        "agent": "CoverageAdequacyReviewAgent",
        "adequacyGrade": "pending",
        "suggestedLimit": None,
        "suggestedDeductible": None,
        "endorsements": [],
        "exclusions": [],
        "summary": "Awaiting LLM coverage adequacy review.",
    }


def _fallback_regulatory(intake: Dict[str, Any]) -> Dict[str, Any]:
    """Structural schema stub only. LLM agent is the sole decision-maker."""
    return {
        "agent": "RegulatoryEligibilityAgent",
        "eligibility": "pending",
        "reasonCodes": [],
        "summary": "Awaiting LLM regulatory eligibility check.",
    }


def _fallback_aggregate(
    intake: Dict[str, Any],
    exposure: Dict[str, Any],
    loss: Dict[str, Any],
    fraud: Dict[str, Any],
    coverage: Dict[str, Any],
    regulatory: Dict[str, Any],
) -> Dict[str, Any]:
    """Structural schema stub only. LLM aggregation agent is the sole decision-maker."""
    return {
        "agent": "PCAggregationDecisionAgent",
        "eligibilityDecision": "pending",
        "compositeScore": None,
        "reasonCodes": [],
        "evidence": [],
        "suggestedAdjustments": {
            "limit": None,
            "deductible": None,
            "endorsements": [],
            "exclusions": [],
        },
        "pricingIndication": {
            "basePremium": None,
            "riskMultiplier": None,
            "indicatedPremium": None,
        },
    }


def _to_decision_document(result: Dict[str, Any]) -> Dict[str, Any]:
    record_id = result.get("id")
    if not record_id:
        record_id = f"{result.get('policyId', 'PC-UNKNOWN')}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"

    return {
        "id": record_id,
        "policyId": result.get("policyId"),
        "instanceId": result.get("instanceId"),
        "applicantName": result.get("applicantName"),
        "lineOfBusiness": result.get("lineOfBusiness"),
        "eligibilityDecision": result.get("eligibilityDecision"),
        "finalStatus": result.get("finalStatus"),
        "underwriterDecision": result.get("underwriterDecision"),
        "underwriter": result.get("underwriter"),
        "underwriterNotes": result.get("underwriterNotes"),
        "decisionTimestampUtc": result.get("decisionTimestampUtc"),
        "reasonCodes": result.get("reasonCodes", []),
        "evidence": result.get("evidence", []),
        "suggestedAdjustments": result.get("suggestedAdjustments", {}),
        "pricingIndication": result.get("pricingIndication", {}),
        "aiRecommendation": result.get("aiRecommendation", {}),
        "intakeSummary": result.get("intakeSummary", {}),
        "screeningSignals": result.get("screeningSignals", {}),
        "writtenAtUtc": datetime.now(timezone.utc).isoformat(),
    }


def _status_recommendation_projection(recommendation: Dict[str, Any]) -> Dict[str, Any]:
    suggested_adjustments = recommendation.get("suggestedAdjustments")
    if not isinstance(suggested_adjustments, dict):
        suggested_adjustments = {}

    pricing_indication = recommendation.get("pricingIndication")
    if not isinstance(pricing_indication, dict):
        pricing_indication = {}

    reason_codes = recommendation.get("reasonCodes")
    if not isinstance(reason_codes, list):
        reason_codes = []

    evidence = recommendation.get("evidence")
    if not isinstance(evidence, list):
        evidence = []

    endorsements = suggested_adjustments.get("endorsements")
    if not isinstance(endorsements, list):
        endorsements = []

    exclusions = suggested_adjustments.get("exclusions")
    if not isinstance(exclusions, list):
        exclusions = []

    return {
        "eligibilityDecision": recommendation.get("eligibilityDecision"),
        "compositeScore": recommendation.get("compositeScore"),
        "reasonCodes": [str(code) for code in reason_codes if code is not None],
        "evidence": [str(item) for item in evidence if item is not None],
        "suggestedAdjustments": {
            "limit": suggested_adjustments.get("limit"),
            "deductible": suggested_adjustments.get("deductible"),
            "endorsements": [str(item) for item in endorsements if item is not None],
            "exclusions": [str(item) for item in exclusions if item is not None],
        },
        "pricingIndication": {
            "basePremium": pricing_indication.get("basePremium"),
            "riskMultiplier": pricing_indication.get("riskMultiplier"),
            "indicatedPremium": pricing_indication.get("indicatedPremium"),
        },
    }


@app.route(route="orchestrators/pc-policy-screening", methods=["POST"])
@app.durable_client_input(client_name="client")
async def start_pc_policy_screening(req: func.HttpRequest, client: df.DurableOrchestrationClient):
    try:
        payload = req.get_json()
    except ValueError:
        return func.HttpResponse(json.dumps({"error": "Request body must be valid JSON."}), status_code=400, mimetype="application/json")

    payload = _normalize_pc_payload(payload)
    errors, warnings = _validate_pc_payload(payload)
    if errors:
        return func.HttpResponse(json.dumps({"error": "Validation failed.", "validationErrors": errors}), status_code=400, mimetype="application/json")

    payload["submittedAtUtc"] = datetime.now(timezone.utc).isoformat()
    payload["validationWarnings"] = warnings
    payload["intakeSource"] = payload.get("intakeSource", "frontend_form")

    instance_id = await client.start_new("PCPolicyScreeningOrchestrator", client_input=payload)
    return func.HttpResponse(json.dumps({"instanceId": instance_id, "validationWarnings": warnings}), status_code=202, mimetype="application/json")


@app.route(route="orchestrators/pc-policy-screening/pdf", methods=["POST"])
@app.durable_client_input(client_name="client")
async def start_pc_policy_screening_from_pdf(req: func.HttpRequest, client: df.DurableOrchestrationClient):
    content_type = (req.headers.get("content-type") or "").lower()
    if "application/pdf" not in content_type:
        return func.HttpResponse(json.dumps({"error": "Content-Type must be application/pdf."}), status_code=415, mimetype="application/json")

    pdf_bytes = req.get_body()
    if not pdf_bytes:
        return func.HttpResponse(json.dumps({"error": "PDF body is empty."}), status_code=400, mimetype="application/json")

    try:
        pdf_text = _extract_text_from_pdf(pdf_bytes)
    except Exception:
        return func.HttpResponse(json.dumps({"error": "Unable to read PDF content."}), status_code=400, mimetype="application/json")

    parser_prompt = (
        "You are parsing a P&C insurance document. The document could be in ANY format: "
        "ACORD application, broker submission, agency quote request, carrier renewal, loss run report, "
        "handwritten form scan, or a free-form letter. Fields may appear under different names, "
        "abbreviations, column headers, or table layouts.\n\n"
        "Your task: extract every P&C intake field you can find and map it to the standard schema below. "
        "Use insurance domain knowledge to recognize equivalent field names.\n\n"
        "Common mappings to watch for:\n"
        "- 'Insured', 'Named Insured', 'Applicant', 'Policyholder' → applicantName\n"
        "- 'LOB', 'Line', 'Type of Policy', 'Coverage Type' → lineOfBusiness (homeowners | personal_auto | commercial_property)\n"
        "- 'State', 'Risk State', 'Location State' → state (2-letter code)\n"
        "- 'Risk Address', 'Location', 'Property Address', 'Premises' → propertyAddress\n"
        "- 'Occupancy', 'Use', 'Occupied By' → occupancyType (owner_occupied | tenant_occupied | vacant | commercial)\n"
        "- 'Construction', 'Const Type', 'Building Type' → constructionType (frame | masonry | steel | mixed)\n"
        "- 'Year Built', 'Year of Construction', 'Built' → yearBuilt\n"
        "- 'Living Area', 'Sq Ft', 'Heated Area', 'Building Size' → squareFeet\n"
        "- 'PPC', 'Protection Class', 'Fire Protection' → protectionClass (1-10)\n"
        "- 'Miles from Coast', 'Distance to Coast', 'Coastal Distance' → distanceToCoastMiles\n"
        "- 'Claims', 'Loss History', 'Loss Runs', 'Prior Losses' → priorLossCount5y, priorLossAmount5y\n"
        "- 'Coverage A', 'Dwelling Limit', 'Policy Limit', 'Coverage Limit' → requestedLimit\n"
        "- 'AOP Deductible', 'Deductible', 'Ded' → deductible\n"
        "- 'Credit Score Tier', 'Insurance Score', 'Credit' → creditBand (excellent | good | fair | poor)\n"
        "- 'Endorsements', 'Additional Coverages', 'Riders' → endorsementsRequested\n"
        "- 'Exclusions', 'Excluded Perils' → exclusionsDeclared\n"
        "- 'RCV', 'Replacement Cost', 'Replacement Value' → replacementCostEstimate\n"
        "- 'Business Type', 'Business Class', 'Occupancy Class' → businessType\n"
        "- 'Vehicle Year', 'Model Year' → vehicleYear\n"
        "- 'Driver Age', 'Primary Driver Age' → driverAge\n"
        "- 'Prior Cancellation', 'Non-Renewed' → hasPriorPolicyCancellation (boolean)\n"
        "- 'SIU', 'Investigation' → hasOpenSiuCase (boolean)\n\n"
        "Return null for any field not found. Do NOT invent values.\n"
        "Output ONLY valid JSON, no markdown.\n\n"
        "Document text:\n"
    ) + pdf_text[:18000]

    extracted = await _run_foundry_json_agent("PCPdfIntakeParserAgent", parser_prompt)

    # If the first attempt returned a dict but is missing critical fields, retry with emphasis
    if isinstance(extracted, dict):
        critical_missing = [
            f for f in ("applicantName", "lineOfBusiness", "state", "requestedLimit")
            if extracted.get(f) in (None, "")
        ]
        if critical_missing:
            retry_prompt = (
                "The previous extraction missed these critical fields: "
                + ", ".join(critical_missing)
                + ". Please re-read the document carefully. These fields may appear under "
                "different names, abbreviations, or in table/grid layouts. "
                "Return the COMPLETE JSON with all fields.\n\n"
                "Document text:\n"
            ) + pdf_text[:18000]
            retry_result = await _run_foundry_json_agent("PCPdfIntakeParserAgent", retry_prompt)
            if isinstance(retry_result, dict):
                # Merge: keep retry values for fields that were missing
                for key, value in retry_result.items():
                    if extracted.get(key) in (None, "") and value not in (None, ""):
                        extracted[key] = value

    if not isinstance(extracted, dict):
        return func.HttpResponse(
            json.dumps({
                "error": "Could not extract intake data from this PDF. The document format may not contain recognizable P&C policy fields.",
                "hint": "Ensure the PDF contains applicant name, line of business, state, property address, and coverage details."
            }),
            status_code=422,
            mimetype="application/json",
        )

    extracted["intakeSource"] = "pdf_upload"
    payload = _normalize_pc_payload(extracted)

    errors, warnings = _validate_pc_payload(payload)
    if errors:
        return func.HttpResponse(
            json.dumps({"error": "Validation failed for extracted PDF data.", "validationErrors": errors, "extractedPayload": payload}),
            status_code=400,
            mimetype="application/json",
        )

    payload["submittedAtUtc"] = datetime.now(timezone.utc).isoformat()
    payload["validationWarnings"] = warnings
    instance_id = await client.start_new("PCPolicyScreeningOrchestrator", client_input=payload)

    return func.HttpResponse(json.dumps({"instanceId": instance_id, "validationWarnings": warnings, "extractedPayload": payload}), status_code=202, mimetype="application/json")


@app.route(route="cases/pending", methods=["GET"])
@app.durable_client_input(client_name="client")
async def get_pending_cases(req: func.HttpRequest, client: df.DurableOrchestrationClient):
    try:
        statuses = await client.get_status_all()
    except TypeError:
        statuses = await client.get_status_all(None, None, None, False)

    pending_cases = []
    for status in statuses or []:
        custom_status = _parse_maybe_json(status.custom_status)
        input_payload = _parse_maybe_json(status.input_)

        if not isinstance(custom_status, dict):
            continue

        phase = custom_status.get("phase")
        runtime = status.runtime_status.name if status.runtime_status else "Unknown"
        if phase != "awaiting_underwriter_review" or runtime not in {"Running", "Pending"}:
            continue

        recommendation = custom_status.get("recommendation") or {}
        if not isinstance(recommendation, dict):
            recommendation = {}

        applicant_name = None
        line_of_business = None
        if isinstance(input_payload, dict):
            applicant_name = input_payload.get("applicantName")
            line_of_business = input_payload.get("lineOfBusiness")

        if not applicant_name:
            applicant_name = custom_status.get("applicantName")
        if not line_of_business:
            line_of_business = custom_status.get("lineOfBusiness")

        pending_cases.append(
            {
                "instanceId": status.instance_id,
                "runtimeStatus": runtime,
                "createdTime": status.created_time.isoformat() if status.created_time else None,
                "lastUpdatedTime": status.last_updated_time.isoformat() if status.last_updated_time else None,
                "applicantName": applicant_name,
                "lineOfBusiness": line_of_business,
                "recommendation": {
                    "eligibilityDecision": recommendation.get("eligibilityDecision"),
                    "compositeScore": recommendation.get("compositeScore"),
                },
            }
        )

    pending_cases.sort(key=lambda x: x.get("lastUpdatedTime") or "", reverse=True)
    return func.HttpResponse(json.dumps({"count": len(pending_cases), "cases": pending_cases}), mimetype="application/json")


@app.route(route="cases/{instance_id}/status", methods=["GET"])
@app.durable_client_input(client_name="client")
async def get_case_status(req: func.HttpRequest, client: df.DurableOrchestrationClient):
    instance_id = req.route_params.get("instance_id")
    if not instance_id:
        return func.HttpResponse(json.dumps({"error": "Missing instance id."}), status_code=400, mimetype="application/json")

    status = await client.get_status(instance_id)
    if status is None:
        return func.HttpResponse(json.dumps({"error": "Case not found."}), status_code=404, mimetype="application/json")

    body = {
        "instanceId": status.instance_id,
        "runtimeStatus": status.runtime_status.name,
        "createdTime": status.created_time.isoformat() if status.created_time else None,
        "lastUpdatedTime": status.last_updated_time.isoformat() if status.last_updated_time else None,
        "input": status.input_,
        "customStatus": status.custom_status,
        "output": status.output,
    }

    return func.HttpResponse(json.dumps(body), mimetype="application/json")


@app.route(route="cases/{instance_id}/decision", methods=["POST"])
@app.durable_client_input(client_name="client")
async def submit_underwriter_decision(req: func.HttpRequest, client: df.DurableOrchestrationClient):
    instance_id = req.route_params.get("instance_id")
    if not instance_id:
        return func.HttpResponse(json.dumps({"error": "Missing instance id."}), status_code=400, mimetype="application/json")

    try:
        decision_payload = req.get_json()
    except ValueError:
        return func.HttpResponse(json.dumps({"error": "Request body must be valid JSON."}), status_code=400, mimetype="application/json")

    decision = str(decision_payload.get("decision", "")).strip().lower()
    if decision not in ALLOWED_DECISIONS:
        return func.HttpResponse(json.dumps({"error": "decision must be 'approve', 'reject', or 'request_more_info'."}), status_code=400, mimetype="application/json")

    status = await client.get_status(instance_id)
    if status is None:
        return func.HttpResponse(json.dumps({"error": "Case not found."}), status_code=404, mimetype="application/json")

    if status.runtime_status.name not in {"Running", "Pending"}:
        return func.HttpResponse(
            json.dumps({"error": f"Case is not active. Current status: {status.runtime_status.name}"}),
            status_code=409,
            mimetype="application/json",
        )

    event_data = {
        "decision": decision,
        "notes": str(decision_payload.get("notes", "")).strip(),
        "underwriter": str(decision_payload.get("underwriter", "Lead Underwriter")).strip() or "Lead Underwriter",
        "timestampUtc": datetime.now(timezone.utc).isoformat(),
    }

    await client.raise_event(instance_id, "UnderwriterDecision", event_data)
    return func.HttpResponse(json.dumps({"message": "Decision submitted. Case state will update shortly.", "instanceId": instance_id}), status_code=202, mimetype="application/json")


@app.route(route="cases/{instance_id}/chat", methods=["POST"])
@app.durable_client_input(client_name="client")
async def chat_case_recommendation(req: func.HttpRequest, client: df.DurableOrchestrationClient):
    instance_id = req.route_params.get("instance_id")
    if not instance_id:
        return func.HttpResponse(json.dumps({"error": "Missing instance id."}), status_code=400, mimetype="application/json")

    try:
        body = req.get_json()
    except ValueError:
        return func.HttpResponse(json.dumps({"error": "Request body must be valid JSON."}), status_code=400, mimetype="application/json")

    question = str(body.get("question", "")).strip()
    if not question:
        return func.HttpResponse(json.dumps({"error": "question is required."}), status_code=400, mimetype="application/json")

    status = await client.get_status(instance_id)
    if status is None:
        return func.HttpResponse(json.dumps({"error": "Case not found."}), status_code=404, mimetype="application/json")

    input_payload = _parse_maybe_json(status.input_)
    custom_status = _parse_maybe_json(status.custom_status)
    output_payload = _parse_maybe_json(status.output)

    if not isinstance(input_payload, dict):
        input_payload = {}
    if not isinstance(custom_status, dict):
        custom_status = {}
    if not isinstance(output_payload, dict):
        output_payload = {}

    recommendation = custom_status.get("recommendation")
    if not isinstance(recommendation, dict):
        recommendation = output_payload.get("recommendation") if isinstance(output_payload.get("recommendation"), dict) else {}

    if not recommendation:
        return func.HttpResponse(
            json.dumps({"error": "Recommendation is not available yet for this case.", "instanceId": instance_id, "runtimeStatus": status.runtime_status.name if status.runtime_status else "Unknown"}),
            status_code=409,
            mimetype="application/json",
        )

    case_context = {
        "instanceId": status.instance_id,
        "runtimeStatus": status.runtime_status.name if status.runtime_status else "Unknown",
        "phase": custom_status.get("phase"),
        "intake": input_payload,
        "recommendation": recommendation,
        "aiRecommendation": {
            "eligibilityDecision": recommendation.get("eligibilityDecision"),
            "compositeScore": recommendation.get("compositeScore"),
            "reasonCodes": recommendation.get("reasonCodes", []),
            "evidence": recommendation.get("evidence", []),
        },
        "coverageAndPricingSuggestion": {
            "suggestedAdjustments": recommendation.get("suggestedAdjustments", {}),
            "pricingIndication": recommendation.get("pricingIndication", {}),
        },
        "finalOutput": output_payload,
    }

    answer_payload = await _run_foundry_json_agent(
        "PCCaseGroundingAgent",
        (
            "You are a case-grounded underwriting assistant. Use ONLY the provided case data. "
            "Answer directly and explain why using recommendation and coverage/pricing details when relevant.\n\n"
            + "AI recommendation JSON:\n"
            + json.dumps(case_context["aiRecommendation"], default=str)
            + "\n\nCoverage and pricing suggestion JSON:\n"
            + json.dumps(case_context["coverageAndPricingSuggestion"], default=str)
            + "\n\nFull case context JSON:\n"
            + json.dumps(case_context, default=str)
            + "\n\nQuestion: "
            + question
        ),
    )

    if not answer_payload or not isinstance(answer_payload, dict) or not str(answer_payload.get("answer", "")).strip():
        return func.HttpResponse(
            json.dumps(
                {
                    "error": "Case-grounded model response unavailable.",
                    "instanceId": instance_id,
                    "runtimeStatus": status.runtime_status.name if status.runtime_status else "Unknown",
                }
            ),
            status_code=503,
            mimetype="application/json",
        )

    return func.HttpResponse(
        json.dumps({
            "instanceId": instance_id,
            "answer": answer_payload.get("answer"),
            "groundedFields": answer_payload.get("evidenceFields", []),
            "reasonCodes": answer_payload.get("reasonCodes", []),
        }),
        mimetype="application/json",
    )


@app.orchestration_trigger(context_name="context")
def PCPolicyScreeningOrchestrator(context: df.DurableOrchestrationContext):
    intake = context.get_input() or {}

    context.set_custom_status(
        {
            "phase": "screening",
            "progress": 15,
            "message": "Running P&C multi-agent screening with durable agent integration.",
            "steps": [
                {"name": "Exposure assessment", "status": "running"},
                {"name": "Loss history assessment", "status": "running"},
                {"name": "Fraud and SIU triage", "status": "running"},
                {"name": "Coverage adequacy review", "status": "running"},
                {"name": "Regulatory eligibility review", "status": "running"},
            ],
        }
    )

    if not REGISTERED_AGENTS:
        context.set_custom_status(
            {
                "phase": "error",
                "progress": 0,
                "message": "LLM agents not initialized. All decisions require AI agents.",
            }
        )
        raise Exception(
            "REGISTERED_AGENTS is empty. LLM agents are required for all screening decisions."
        )

    # Initialize structural schema stubs — LLM agents fill in all actual values
    exposure = _fallback_exposure(intake)
    loss = _fallback_loss(intake)
    fraud = _fallback_fraud(intake)
    coverage = _fallback_coverage(intake)
    regulatory = _fallback_regulatory(intake)

    exposure_agent = app.get_agent(context, "ExposureAssessmentAgent")
    loss_agent = app.get_agent(context, "LossHistoryAssessmentAgent")
    fraud_agent = app.get_agent(context, "FraudSiuTriageAgent")
    coverage_agent = app.get_agent(context, "CoverageAdequacyReviewAgent")
    regulatory_agent = app.get_agent(context, "RegulatoryEligibilityAgent")

    intake_json = json.dumps(intake, sort_keys=True)
    agent_tasks = [
        exposure_agent.run(
            messages=(
                f"Assess exposure risk for this P&C intake. Return ONLY this JSON:\n"
                '{"exposureScore": <0-100>, "exposureBand": "low|medium|high", "perilHighlights": ["..."], "summary": "..."}\n'
                f"Intake: {intake_json}"
            ),
            session=exposure_agent.create_session(session_id=f"{context.instance_id}-exposure"),
        ),
        loss_agent.run(
            messages=(
                f"Assess 5-year loss history for this P&C intake. Return ONLY this JSON:\n"
                '{"lossScore": <0-100>, "severityBand": "low|medium|high", "evidence": ["..."], "summary": "..."}\n'
                f"Intake: {intake_json}"
            ),
            session=loss_agent.create_session(session_id=f"{context.instance_id}-loss"),
        ),
        fraud_agent.run(
            messages=(
                f"Triage SIU/fraud risk for this P&C intake. Return ONLY this JSON:\n"
                '{"siuScore": <0-100>, "referral": true|false, "flags": ["..."], "summary": "..."}\n'
                f"Intake: {intake_json}"
            ),
            session=fraud_agent.create_session(session_id=f"{context.instance_id}-fraud"),
        ),
        coverage_agent.run(
            messages=(
                f"Review coverage adequacy for this P&C intake. Return ONLY this JSON:\n"
                '{"adequacyGrade": "adequate|underinsured|overinsured", "suggestedLimit": <number>, "suggestedDeductible": <number>, "endorsements": ["..."], "exclusions": ["..."], "summary": "..."}\n'
                f"Intake: {intake_json}"
            ),
            session=coverage_agent.create_session(session_id=f"{context.instance_id}-coverage"),
        ),
        regulatory_agent.run(
            messages=(
                f"Validate state/product eligibility for this P&C intake. Return ONLY this JSON:\n"
                '{"eligibility": "eligible|refer|decline", "reasonCodes": ["..."], "summary": "..."}\n'
                f"Intake: {intake_json}"
            ),
            session=regulatory_agent.create_session(session_id=f"{context.instance_id}-regulatory"),
        ),
    ]

    agent_results = yield context.task_all(agent_tasks)

    maybe_exposure = _extract_agent_json_from_orchestration_result(agent_results[0])
    maybe_loss = _extract_agent_json_from_orchestration_result(agent_results[1])
    maybe_fraud = _extract_agent_json_from_orchestration_result(agent_results[2])
    maybe_coverage = _extract_agent_json_from_orchestration_result(agent_results[3])
    maybe_regulatory = _extract_agent_json_from_orchestration_result(agent_results[4])

    if isinstance(maybe_exposure, dict):
        exposure.update(maybe_exposure)
    if isinstance(maybe_loss, dict):
        loss.update(maybe_loss)
    if isinstance(maybe_fraud, dict):
        fraud.update(maybe_fraud)
    if isinstance(maybe_coverage, dict):
        coverage.update(maybe_coverage)
    if isinstance(maybe_regulatory, dict):
        regulatory.update(maybe_regulatory)

    context.set_custom_status(
        {
            "phase": "aggregating",
            "progress": 72,
            "message": "Aggregating P&C screening outcomes.",
            "steps": [
                {"name": "Exposure assessment", "status": "completed"},
                {"name": "Loss history assessment", "status": "completed"},
                {"name": "Fraud and SIU triage", "status": "completed"},
                {"name": "Coverage adequacy review", "status": "completed"},
                {"name": "Regulatory eligibility review", "status": "completed"},
            ],
        }
    )

    # Start with a structural schema stub — aggregation LLM agent fills all decision fields
    recommendation = _fallback_aggregate(intake, exposure, loss, fraud, coverage, regulatory)
    aggregation_agent = app.get_agent(context, "PCAggregationDecisionAgent")
    aggregation_payload = json.dumps(
        {
            "intake": intake,
            "exposure": exposure,
            "lossHistory": loss,
            "fraudSiu": fraud,
            "coverage": coverage,
            "regulatory": regulatory,
        },
        sort_keys=True,
    )
    aggregation_task = aggregation_agent.run(
        messages=(
            "Synthesize these P&C screening results into a final underwriting recommendation. Return ONLY this JSON:\n"
            '{"eligibilityDecision": "eligible|refer|decline", "compositeScore": <0-100>, '
            '"reasonCodes": ["..."], "evidence": ["..."], '
            '"suggestedAdjustments": {"limit": <number>, "deductible": <number>, "endorsements": ["..."], "exclusions": ["..."]}, '
            '"pricingIndication": {"basePremium": <number>, "riskMultiplier": <number>, "indicatedPremium": <number>}, '
            '"summary": "..."}\n'
            f"Screening results: {aggregation_payload}"
        ),
        session=aggregation_agent.create_session(session_id=f"{context.instance_id}-aggregation"),
    )
    aggregation_result = yield aggregation_task
    maybe_recommendation = _extract_agent_json_from_orchestration_result(aggregation_result)
    if isinstance(maybe_recommendation, dict):
        recommendation.update(maybe_recommendation)

    recommendation_summary = _status_recommendation_projection(recommendation)
    
    context.set_custom_status(
        {
            "phase": "awaiting_underwriter_review",
            "progress": 90,
            "message": "Awaiting underwriter decision.",
            "applicantName": intake.get("applicantName"),
            "lineOfBusiness": intake.get("lineOfBusiness"),
            "recommendation": recommendation_summary,
        }
    )

    underwriter_decision = yield context.wait_for_external_event("UnderwriterDecision")

    final_result = yield context.call_activity(
        "FinalizeCaseActivity",
        {
            "instanceId": context.instance_id,
            "intake": intake,
            "recommendation": recommendation,
            "assessments": {
                "exposure": exposure,
                "lossHistory": loss,
                "fraudSiu": fraud,
                "coverage": coverage,
                "regulatory": regulatory,
            },
            "underwriterDecision": underwriter_decision,
        },
    )

    cosmos_write = yield context.call_activity("PersistDecisionActivity", final_result)
    final_result["cosmosWrite"] = cosmos_write

    context.set_custom_status(
        {
            "phase": "completed",
            "progress": 100,
            "message": "Case completed.",
            "finalDecision": final_result,
        }
    )

    return final_result


@app.activity_trigger(input_name="payload")
def FinalizeCaseActivity(payload: Dict[str, Any]):
    instance_id = payload.get("instanceId")
    intake = payload.get("intake", {})
    recommendation = payload.get("recommendation", {})
    assessments = payload.get("assessments", {})
    decision = payload.get("underwriterDecision", {})

    if isinstance(intake, str):
        try:
            intake = json.loads(intake)
        except json.JSONDecodeError:
            intake = {}

    if isinstance(recommendation, str):
        try:
            recommendation = json.loads(recommendation)
        except json.JSONDecodeError:
            recommendation = {}

    if isinstance(assessments, str):
        try:
            assessments = json.loads(assessments)
        except json.JSONDecodeError:
            assessments = {}

    if isinstance(decision, str):
        try:
            decision = json.loads(decision)
        except json.JSONDecodeError:
            decision = {"decision": decision}

    if not isinstance(intake, dict):
        intake = {}
    if not isinstance(recommendation, dict):
        recommendation = {}
    if not isinstance(assessments, dict):
        assessments = {}

    decision_value = str(decision.get("decision", "reject")).strip().lower()
    eligibility = str(recommendation.get("eligibilityDecision", "refer"))
    recommendation_full = _status_recommendation_projection(recommendation)

    if decision_value == "approve":
        final_status = "approved"
    elif decision_value == "request_more_info":
        final_status = "need_more_information"
    else:
        final_status = "rejected"

    return {
        "instanceId": instance_id,
        "policyId": f"PC-{abs(hash(intake.get('applicantName', 'anon'))) % 999999:06d}",
        "applicantName": intake.get("applicantName"),
        "lineOfBusiness": intake.get("lineOfBusiness"),
        "state": intake.get("state"),
        "eligibilityDecision": eligibility,
        "underwriter": decision.get("underwriter", "Lead Underwriter"),
        "underwriterDecision": decision_value,
        "underwriterNotes": decision.get("notes", ""),
        "decisionTimestampUtc": decision.get("timestampUtc"),
        "reasonCodes": recommendation_full.get("reasonCodes", []),
        "evidence": recommendation_full.get("evidence", []),
        "suggestedAdjustments": recommendation_full.get("suggestedAdjustments", {}),
        "pricingIndication": recommendation_full.get("pricingIndication", {}),
        "aiRecommendation": recommendation_full,
        "intakeSummary": intake,
        "screeningSignals": {
            "exposure": assessments.get("exposure", {}),
            "lossHistory": assessments.get("lossHistory", {}),
            "fraudSiu": assessments.get("fraudSiu", {}),
            "coverage": assessments.get("coverage", {}),
            "regulatory": assessments.get("regulatory", {}),
        },
        "finalStatus": final_status,
    }


@app.activity_trigger(input_name="payload")
@app.cosmos_db_output(
    arg_name="decisionDocument",
    database_name="%COSMOS_DATABASE_NAME%",
    container_name="%COSMOS_CONTAINER_NAME%",
    connection="COSMOS_CONNECTION",
)
def PersistDecisionActivity(payload: Dict[str, Any], decisionDocument: func.Out[func.Document]):
    decision_value = str(payload.get("underwriterDecision", "")).strip().lower()
    if decision_value not in {"approve", "reject"}:
        return {
            "status": "skipped",
            "reason": "Decision is not final. Only approve/reject are persisted.",
            "decision": decision_value,
        }

    document = _to_decision_document(payload)
    decisionDocument.set(func.Document.from_dict(document))

    return {
        "status": "succeeded",
        "database": os.getenv("COSMOS_DATABASE_NAME", "policydb"),
        "container": os.getenv("COSMOS_CONTAINER_NAME", "decision"),
        "id": document["id"],
    }
