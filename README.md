# P&C Policy Screening — Durable Multi-Agent System

An end-to-end Property & Casualty underwriting screening application. Applicants
submit risk data through a form or PDF upload. Five AI agents screen the case in
parallel, an aggregation agent produces a recommendation, and the orchestration
pauses for a human underwriter to approve, reject, or request more information.

```
 ┌─────────────────────────────────────────────────────────────────────┐
 │                        FRONTEND  (Next.js 14)                      │
 │                                                                     │
 │   /                    /cases/[id]              /underwriter        │
 │   Intake form          Case timeline            Pending queue       │
 │   + PDF upload         + progress bar           + AI chat panel     │
 │                        + recommendation         + decision actions  │
 └────────────┬───────────────────┬──────────────────────┬─────────────┘
              │                   │                      │
              │ POST /orchestrators/pc-policy-screening  │
              │                   │ GET /cases/{id}/status
              │                   │                      │ POST /cases/{id}/decision
              │                   │                      │ POST /cases/{id}/chat
 ─────────────┼───────────────────┼──────────────────────┼─────────────
              ▼                   ▼                      ▼
 ┌─────────────────────────────────────────────────────────────────────┐
 │                   BACKEND  (Azure Durable Functions)                │
 │                                                                     │
 │  ┌─────────────────────────────────────────────────────────────┐    │
 │  │            PCPolicyScreeningOrchestrator                    │    │
 │  │                                                             │    │
 │  │   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐    │    │
 │  │   │  Exposure     │  │  Loss        │  │  Fraud/SIU   │    │    │
 │  │   │  Assessment   │  │  History     │  │  Triage      │    │    │
 │  │   │  Agent        │  │  Agent       │  │  Agent       │    │    │
 │  │   └──────┬───────┘  └──────┬───────┘  └──────┬───────┘    │    │
 │  │          │                 │                  │             │    │
 │  │   ┌──────┴───────┐  ┌─────┴────────┐        │             │    │
 │  │   │  Coverage     │  │  Regulatory   │        │             │    │
 │  │   │  Adequacy     │  │  Eligibility  │        │             │    │
 │  │   │  Agent        │  │  Agent        │        │             │    │
 │  │   └──────┬───────┘  └──────┬────────┘        │             │    │
 │  │          │                 │                  │             │    │
 │  │          └─────────────────┼──────────────────┘             │    │
 │  │                            ▼                                │    │
 │  │              ┌──────────────────────────┐                   │    │
 │  │              │  Aggregation Decision    │                   │    │
 │  │              │  Agent (fan-in)          │                   │    │
 │  │              └────────────┬─────────────┘                   │    │
 │  │                           │                                 │    │
 │  │                           ▼                                 │    │
 │  │              wait_for_external_event                        │    │
 │  │              ("UnderwriterDecision")                        │    │
 │  │                           │                                 │    │
 │  │                           ▼                                 │    │
 │  │              ┌──────────────────────────┐                   │    │
 │  │              │  FinalizeCaseActivity    │                   │    │
 │  │              └────────────┬─────────────┘                   │    │
 │  │                           │                                 │    │
 │  │                           ▼                                 │    │
 │  │              ┌──────────────────────────┐                   │    │
 │  │              │  PersistDecisionActivity │                   │    │
 │  │              │  (Cosmos DB write)       │                   │    │
 │  │              └──────────────────────────┘                   │    │
 │  └─────────────────────────────────────────────────────────────┘    │
 │                                                                     │
 │  ┌──────────────────┐   ┌──────────────────┐                       │
 │  │ PDF Parser Agent │   │ Case Q&A Agent   │                       │
 │  │ (GPT-5.4)        │   │ (grounded chat)  │                       │
 │  └──────────────────┘   └──────────────────┘                       │
 └──────────┬───────────────────────┬──────────────────────────────────┘
            │                       │
            ▼                       ▼
 ┌────────────────┐      ┌────────────────────┐      ┌────────────────┐
 │ Durable Task   │      │ Microsoft Foundry  │      │ Cosmos DB      │
 │ Scheduler      │      │ Project (GPT-5.4)  │      │ (decisions)    │
 │ (orch state)   │      │ (all model calls)  │      │                │
 └────────────────┘      └────────────────────┘      └────────────────┘
```

---

## Tech Stack

| Layer          | Technology                                                    |
|----------------|---------------------------------------------------------------|
| Frontend       | Next.js 14 (App Router), React 18, TypeScript, Tailwind CSS  |
| Backend        | Azure Functions Python v2, Azure Durable Functions           |
| AI Agents      | Microsoft Agent Framework, Azure AI Agent Server SDK          |
| Model Access   | Microsoft Foundry Project → GPT-5.4                          |
| Orchestration  | Durable Task Scheduler (DTS)                                 |
| Persistence    | Azure Cosmos DB (decision records)                           |
| Storage        | Azurite (local) / Azure Storage (deployed)                   |
| Auth           | Azure Identity (`DefaultAzureCredential`)                    |
| Infrastructure | Bicep + Azure Developer CLI (AZD)                            |

---

## Quick Start

### Prerequisites

- Python 3.11+
- Node.js 18+
- Azure Functions Core Tools v4 (`func`)
- Azurite (local storage emulator): `npm install -g azurite`
- Azure CLI (`az`) with access to your Foundry project and DTS instance

### 1. Azure Login

```powershell
az login --tenant <your-tenant-id>
```

### 2. Start Azurite

```powershell
azurite --silent
```

### 3. Start Backend

```powershell
cd backend-python-durable
cp local.settings.json local.settings.json   # then edit with your endpoints
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
func start
```

The backend runs at **http://localhost:7071**.

### 4. Start Frontend

```powershell
cd frontend-ui
cp .env.local.sample .env.local
npm install
npm run dev
```

The UI runs at **http://localhost:3000**.

---

## Configuration

### Backend (`local.settings.json`)

| Variable                                | Purpose                                          |
|-----------------------------------------|--------------------------------------------------|
| `AzureWebJobsStorage`                  | `UseDevelopmentStorage=true` for local Azurite   |
| `DURABLE_TASK_SCHEDULER_CONNECTION_STRING` | DTS endpoint with auth method                |
| `TASKHUB_NAME`                          | DTS task hub name                                |
| `FOUNDRY_PROJECT_ENDPOINT`              | Microsoft Foundry project URL                    |
| `FOUNDRY_MODEL_DEPLOYMENT_NAME`         | Model deployment (e.g. `gpt-5.4`)               |
| `COSMOS_ENDPOINT`                       | Cosmos DB account endpoint                       |
| `COSMOS_CONNECTION__accountEndpoint`    | Same endpoint for output binding                 |
| `COSMOS_DATABASE_NAME`                  | Database name (default: `policydb`)              |
| `COSMOS_CONTAINER_NAME`                 | Container name (default: `decision`)             |

### Frontend (`.env.local`)

| Variable                   | Purpose                          |
|----------------------------|----------------------------------|
| `NEXT_PUBLIC_API_BASE_URL` | Backend URL (default: `http://localhost:7071/api`) |

---

## API Endpoints

| Method | Route                                       | Purpose                              |
|--------|---------------------------------------------|--------------------------------------|
| POST   | `/api/orchestrators/pc-policy-screening`    | Submit intake form, start screening  |
| POST   | `/api/orchestrators/pc-policy-screening/pdf`| Upload PDF, AI-extract fields, start |
| GET    | `/api/cases/pending`                        | List cases awaiting underwriter      |
| GET    | `/api/cases/{instanceId}/status`            | Get case status and recommendation   |
| POST   | `/api/cases/{instanceId}/decision`          | Submit approve/reject/request-info   |
| POST   | `/api/cases/{instanceId}/chat`              | Ask AI about a specific case         |

---

## Input: Intake Payload

Submit via the form or extracted from PDF by GPT-5.4.

```json
{
  "applicantName": "Taylor Brooks",
  "lineOfBusiness": "homeowners",
  "state": "TX",
  "propertyAddress": "123 Main St, Dallas, TX 75201",
  "occupancyType": "owner_occupied",
  "constructionType": "masonry",
  "yearBuilt": 2008,
  "squareFeet": 2200,
  "protectionClass": 4,
  "distanceToCoastMiles": 280,
  "priorLossCount5y": 1,
  "priorLossAmount5y": 12000,
  "requestedLimit": 650000,
  "deductible": 2500,
  "creditBand": "good",
  "replacementCostEstimate": 620000,
  "endorsementsRequested": ["water_backup", "ordinance_or_law"],
  "exclusionsDeclared": ["flood"],
  "hasPriorPolicyCancellation": false,
  "hasOpenSiuCase": false
}
```

### Field Reference

| Field                       | Type      | Constraints / Allowed Values                                  |
|-----------------------------|-----------|---------------------------------------------------------------|
| `applicantName`             | string    | Required                                                      |
| `lineOfBusiness`            | string    | `homeowners`, `personal_auto`, `commercial_property`          |
| `state`                     | string    | 2-letter code: AZ CA CO FL GA IL MD NC NJ NV NY OH PA SC TX VA WA |
| `propertyAddress`           | string    | Required                                                      |
| `occupancyType`             | string    | `owner_occupied`, `tenant_occupied`, `vacant`, `commercial`   |
| `constructionType`          | string    | `frame`, `masonry`, `steel`, `mixed`                          |
| `yearBuilt`                 | integer   | 1850 – current year                                           |
| `squareFeet`                | integer   | 300 – 200,000                                                 |
| `protectionClass`           | integer   | 1 – 10                                                        |
| `distanceToCoastMiles`      | number    | 0 – 2,000                                                     |
| `priorLossCount5y`          | integer   | 0 – 50                                                        |
| `priorLossAmount5y`         | number    | 0 – 10,000,000                                                |
| `requestedLimit`            | number    | 25,000 – 50,000,000                                           |
| `deductible`                | number    | 250 – 500,000                                                 |
| `creditBand`                | string    | `excellent`, `good`, `fair`, `poor`                           |
| `endorsementsRequested`     | string[]  | Optional list                                                  |
| `exclusionsDeclared`        | string[]  | Optional list                                                  |
| `replacementCostEstimate`   | number    | Optional                                                       |
| `hasPriorPolicyCancellation`| boolean   | Optional (default false)                                       |
| `hasOpenSiuCase`            | boolean   | Optional (default false)                                       |
| `businessType`              | string    | Required when LOB is `commercial_property`                     |
| `vehicleYear`               | integer   | Required when LOB is `personal_auto`                           |
| `driverAge`                 | integer   | Required when LOB is `personal_auto`                           |

### PDF Upload

POST a PDF to `/api/orchestrators/pc-policy-screening/pdf` with
`Content-Type: application/pdf`. GPT-5.4 extracts the fields above from any
document format — ACORD forms, broker submissions, agency applications, or
free-form letters. Field names in the PDF do not need to match the schema;
the model maps common insurance terminology automatically.

---

## Output: Screening Result

After the five screening agents run in parallel and the aggregation agent
synthesizes results, the orchestration pauses with this recommendation:

```json
{
  "eligibilityDecision": "eligible",
  "compositeScore": 76,
  "reasonCodes": [
    "NO_PRIOR_LOSSES_FAVORABLE",
    "REGULATORY_ELIGIBLE",
    "LIMIT_ABOVE_REPLACEMENT_COST_FLAG"
  ],
  "evidence": [
    "Masonry construction reduces wind/fire vulnerability",
    "Protection class 4 indicates good fire response",
    "1 prior loss of $12,000 — low severity"
  ],
  "suggestedAdjustments": {
    "limit": 625000,
    "deductible": 2500,
    "endorsements": ["water_backup", "ordinance_or_law"],
    "exclusions": ["flood"]
  },
  "pricingIndication": {
    "basePremium": 1850,
    "riskMultiplier": 1.12,
    "indicatedPremium": 2072
  }
}
```

### Output Field Reference

| Field                  | Description                                                       |
|------------------------|-------------------------------------------------------------------|
| `eligibilityDecision`  | `eligible`, `refer`, or `decline`                                 |
| `compositeScore`       | 0–100 risk score (higher = more favorable)                        |
| `reasonCodes`          | Machine-readable codes explaining the decision                    |
| `evidence`             | Human-readable evidence statements from agent assessments         |
| `suggestedAdjustments` | Recommended limit, deductible, endorsements, and exclusions       |
| `pricingIndication`    | Base premium, risk multiplier, and indicated premium              |

Reason codes are displayed as human-readable descriptions in the UI (e.g.
`NO_PRIOR_LOSSES_FAVORABLE` → "No prior losses in past 5 years — favorable
risk indicator").

---

## Screening Agents

All agents run through Microsoft Foundry Project using GPT-5.4.

| Agent                         | Role                                                  |
|-------------------------------|-------------------------------------------------------|
| ExposureAssessmentAgent       | Peril risk from construction, location, coastal proximity |
| LossHistoryAssessmentAgent    | 5-year loss count and severity scoring                |
| FraudSiuTriageAgent           | SIU flags, cancellations, limit-to-loss mismatches    |
| CoverageAdequacyReviewAgent   | Limit vs. replacement cost, endorsement/exclusion fit |
| RegulatoryEligibilityAgent    | State + product eligibility rules                     |
| PCAggregationDecisionAgent    | Synthesizes all 5 into final recommendation + pricing |
| PCPdfIntakeParserAgent        | Extracts intake fields from any PDF format            |
| PCCaseGroundingAgent          | Answers underwriter questions grounded in case data   |

---

## Underwriter Workflow

1. Orchestration pauses at `awaiting_underwriter_review` after aggregation.
2. The `/underwriter` page shows all pending cases with recommendation details.
3. Underwriter reviews reason codes, evidence, pricing, and coverage suggestions.
4. Underwriter can ask AI questions grounded in that specific case's data.
5. Underwriter submits one of: **Approve**, **Reject**, or **Request More Info**.
6. The orchestration resumes, finalizes the case, and persists to Cosmos DB.

---

## Final Decision Output

After the underwriter acts, the completed case includes:

```json
{
  "instanceId": "d565493d...",
  "policyId": "PC-895157",
  "applicantName": "Taylor Brooks",
  "lineOfBusiness": "homeowners",
  "state": "TX",
  "finalStatus": "approved",
  "underwriterDecision": "approve",
  "underwriter": "Senior Underwriter",
  "underwriterNotes": "Risk acceptable after AI screening review.",
  "eligibilityDecision": "eligible",
  "reasonCodes": ["..."],
  "evidence": ["..."],
  "suggestedAdjustments": { "..." },
  "pricingIndication": { "..." },
  "screeningSignals": {
    "exposure": { "..." },
    "lossHistory": { "..." },
    "fraudSiu": { "..." },
    "coverage": { "..." },
    "regulatory": { "..." }
  }
}
```

This record is persisted to Cosmos DB for audit trail purposes.

---

## Project Structure

```
policy-screening-pac/
├── azure.yaml                    # AZD project definition
├── backend-python-durable/
│   ├── function_app.py           # All endpoints, agents, orchestrator
│   ├── host.json                 # Durable Functions + DTS config
│   ├── requirements.txt          # Python dependencies
│   ├── .env.template             # Template for local.settings.json
│   └── local.settings.json       # Local config (not committed)
├── frontend-ui/
│   ├── app/
│   │   ├── page.tsx              # Intake form + PDF upload
│   │   ├── cases/[id]/page.tsx   # Case timeline + recommendation
│   │   └── underwriter/page.tsx  # Pending queue + chat + decisions
│   ├── lib/
│   │   ├── api.ts                # Backend API client
│   │   └── reasonCodes.ts        # Reason code → human label mapping
│   ├── package.json
│   └── .env.local.sample
└── infra/
    ├── main.bicep                # All Azure resources
    ├── main.parameters.json      # Default parameter values
    └── deploy.ps1                # CLI deployment script
```

---

## Deployment

```powershell
# Using AZD
azd up

# Or direct Bicep
cd infra
.\deploy.ps1 -SubscriptionId <sub> -ResourceGroupName <rg>
```

Deploys: Function App, Static Web App, Cosmos DB, Storage, App Insights,
Log Analytics, managed identity with RBAC role assignments.
