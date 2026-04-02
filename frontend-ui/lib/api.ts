export type PcIntakePayload = {
  applicantName: string;
  lineOfBusiness: "homeowners" | "personal_auto" | "commercial_property";
  state: string;
  propertyAddress: string;
  occupancyType: "owner_occupied" | "tenant_occupied" | "vacant" | "commercial";
  constructionType: "frame" | "masonry" | "steel" | "mixed";
  yearBuilt: number;
  squareFeet: number;
  protectionClass: number;
  distanceToCoastMiles: number;
  priorLossCount5y: number;
  priorLossAmount5y: number;
  requestedLimit: number;
  deductible: number;
  creditBand: "excellent" | "good" | "fair" | "poor";
  endorsementsRequested?: string[];
  exclusionsDeclared?: string[];
  replacementCostEstimate?: number;
  hasPriorPolicyCancellation?: boolean;
  hasOpenSiuCase?: boolean;
  businessType?: string;
  vehicleYear?: number;
  driverAge?: number;
};

export type CaseStatus = {
  instanceId: string;
  runtimeStatus: string;
  createdTime?: string;
  lastUpdatedTime?: string;
  input?: Record<string, unknown> | string;
  customStatus?: {
    phase?: string;
    progress?: number;
    message?: string;
    steps?: { name: string; status: string }[];
    recommendation?: {
      eligibilityDecision?: "eligible" | "refer" | "decline";
      compositeScore?: number;
      reasonCodes?: string[];
      evidence?: string[];
      suggestedAdjustments?: {
        limit?: number;
        deductible?: number;
        endorsements?: string[];
        exclusions?: string[];
      };
      pricingIndication?: {
        basePremium?: number;
        riskMultiplier?: number;
        indicatedPremium?: number;
      };
    };
    finalDecision?: Record<string, unknown>;
  };
  output?: Record<string, unknown>;
};

export type PendingCase = {
  instanceId: string;
  runtimeStatus: string;
  createdTime?: string;
  lastUpdatedTime?: string;
  applicantName?: string;
  lineOfBusiness?: string;
  recommendation?: {
    eligibilityDecision?: string;
    compositeScore?: number;
  };
};

export type CaseChatResponse = {
  instanceId: string;
  answer: string;
  groundedFields?: string[];
  reasonCodes?: string[];
};

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:7071/api";

export async function startCase(payload: PcIntakePayload): Promise<{ instanceId: string }> {
  const response = await fetch(`${API_BASE}/orchestrators/pc-policy-screening`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });

  if (!response.ok) {
    const detail = await safeError(response, `Unable to start case: ${response.status}`);
    throw new Error(detail);
  }

  return response.json();
}

export async function startCaseFromPdf(file: File): Promise<{ instanceId: string; extractedPayload?: Record<string, unknown> }> {
  const bytes = await file.arrayBuffer();
  const response = await fetch(`${API_BASE}/orchestrators/pc-policy-screening/pdf`, {
    method: "POST",
    headers: {
      "Content-Type": "application/pdf",
      "X-File-Name": file.name
    },
    body: bytes
  });

  if (!response.ok) {
    const detail = await safeError(response, `Unable to start case from PDF: ${response.status}`);
    throw new Error(detail);
  }

  return response.json();
}

export async function getCaseStatus(instanceId: string): Promise<CaseStatus> {
  const response = await fetch(`${API_BASE}/cases/${instanceId}/status`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Unable to fetch case status: ${response.status}`);
  }

  return response.json();
}

export async function getPendingCases(): Promise<PendingCase[]> {
  const response = await fetch(`${API_BASE}/cases/pending`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Unable to fetch pending cases: ${response.status}`);
  }

  const data = await response.json();
  return Array.isArray(data.cases) ? data.cases : [];
}

export async function submitDecision(
  instanceId: string,
  decision: "approve" | "reject" | "request_more_info",
  notes: string
): Promise<void> {
  const response = await fetch(`${API_BASE}/cases/${instanceId}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, notes, underwriter: "Senior Underwriter" })
  });

  if (!response.ok) {
    throw new Error(`Unable to submit decision: ${response.status}`);
  }
}

export async function askCaseQuestion(instanceId: string, question: string): Promise<CaseChatResponse> {
  const response = await fetch(`${API_BASE}/cases/${instanceId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question })
  });

  if (!response.ok) {
    const detail = await safeError(response, `Unable to ask question: ${response.status}`);
    throw new Error(detail);
  }

  return response.json();
}

async function safeError(response: Response, fallback: string): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.error === "string") {
      return body.error;
    }
    if (Array.isArray(body?.validationErrors)) {
      return `${fallback} - ${body.validationErrors.join(", ")}`;
    }
    return fallback;
  } catch {
    return fallback;
  }
}
