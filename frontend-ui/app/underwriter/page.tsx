"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { CaseStatus, PendingCase, askCaseQuestion, getCaseStatus, getPendingCases, submitDecision } from "@/lib/api";
import { formatReasonCode } from "@/lib/reasonCodes";

type ChatMessage = {
  role: "user" | "assistant";
  text: string;
};

function formatCurrency(value?: number) {
  if (typeof value !== "number") return "-";
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 }).format(value);
}

function parseInput(input: unknown): Record<string, unknown> {
  if (!input) return {};
  if (typeof input === "string") {
    try {
      const parsed = JSON.parse(input);
      return typeof parsed === "object" && parsed !== null ? (parsed as Record<string, unknown>) : {};
    } catch {
      return {};
    }
  }
  return typeof input === "object" && input !== null ? (input as Record<string, unknown>) : {};
}

export default function UnderwriterQueuePage() {
  const [pendingCases, setPendingCases] = useState<PendingCase[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedCase, setSelectedCase] = useState<CaseStatus | null>(null);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);

  useEffect(() => {
    let timer: NodeJS.Timeout | null = null;

    const loadPending = async () => {
      try {
        const cases = await getPendingCases();
        setPendingCases(cases);
        if (!selectedId && cases.length > 0) {
          setSelectedId(cases[0].instanceId);
        }
        if (selectedId && !cases.some((c) => c.instanceId === selectedId)) {
          setSelectedId(cases.length > 0 ? cases[0].instanceId : null);
        }
        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load pending cases");
      }
    };

    loadPending();
    timer = setInterval(loadPending, 5000);
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId) {
      setSelectedCase(null);
      setChatMessages([]);
      return;
    }

    let timer: NodeJS.Timeout | null = null;
    const loadCase = async () => {
      try {
        const status = await getCaseStatus(selectedId);
        setSelectedCase(status);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load case details");
      }
    };

    loadCase();
    timer = setInterval(loadCase, 3000);

    return () => {
      if (timer) clearInterval(timer);
    };
  }, [selectedId]);

  const canDecide = useMemo(() => selectedCase?.customStatus?.phase === "awaiting_underwriter_review", [selectedCase]);
  const intake = useMemo(() => parseInput(selectedCase?.input), [selectedCase?.input]);
  const recommendation = selectedCase?.customStatus?.recommendation;

  async function decide(decision: "approve" | "reject" | "request_more_info") {
    if (!selectedId) return;

    try {
      setSubmitting(true);
      await submitDecision(selectedId, decision, notes);
      const [cases, status] = await Promise.all([getPendingCases(), getCaseStatus(selectedId)]);
      setPendingCases(cases);
      setSelectedCase(status);
      if (!cases.some((c) => c.instanceId === selectedId)) {
        setSelectedId(cases.length > 0 ? cases[0].instanceId : null);
      }
      setNotes("");
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Decision submission failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function sendChatQuestion() {
    if (!selectedId) return;
    const question = chatInput.trim();
    if (!question) return;

    const nextMessages: ChatMessage[] = [...chatMessages, { role: "user", text: question }];
    setChatMessages(nextMessages);
    setChatInput("");
    setChatLoading(true);

    try {
      const response = await askCaseQuestion(selectedId, question);
      setChatMessages([...nextMessages, { role: "assistant", text: response.answer }]);
    } catch (e) {
      const message = e instanceof Error ? e.message : "Unable to get response.";
      setChatMessages([...nextMessages, { role: "assistant", text: `Error: ${message}` }]);
    } finally {
      setChatLoading(false);
    }
  }

  return (
    <main className="mx-auto min-h-screen w-full max-w-[1520px] px-4 py-4 lg:px-8 lg:py-6">
      <div className="mb-5 flex gap-2">
        <Link href="/" className="rounded-full bg-[#e6deca] px-4 py-2 text-sm font-semibold text-[#1f2a22]">
          P&C Intake
        </Link>
        <Link href="/underwriter" className="rounded-full bg-[#0f766e] px-4 py-2 text-sm font-semibold text-white">
          Underwriter Queue
        </Link>
      </div>

      <div className="grid gap-4 lg:grid-cols-[360px_1fr] xl:grid-cols-[400px_1fr]">
        <aside className="rounded-2xl border border-[#d8cfbc] bg-[#f8f4ea]/90 p-4 xl:p-5">
          <h1 className="text-2xl font-semibold">Pending Referrals</h1>
          <p className="mt-1 text-sm text-[#5e5a52]">Cases waiting for underwriter action</p>

          <div className="mt-4 space-y-2">
            {pendingCases.length === 0 && <p className="rounded-lg bg-white p-3 text-sm text-[#5e5a52]">No pending cases.</p>}
            {pendingCases.map((item) => (
              <button
                key={item.instanceId}
                onClick={() => setSelectedId(item.instanceId)}
                className={`w-full rounded-xl border p-3 text-left transition ${selectedId === item.instanceId ? "border-[#0f766e] bg-[#e8f6f3]" : "border-[#dccfb7] bg-white hover:border-[#b9ad96]"}`}
              >
                <p className="text-sm font-semibold text-[#1f2a22]">{item.applicantName || "Unknown applicant"}</p>
                <p className="mt-1 text-xs text-[#5e5a52]">LOB: {item.lineOfBusiness || "-"}</p>
                <p className="mt-1 text-xs text-[#5e5a52]">
                  {item.recommendation?.eligibilityDecision || "refer"} | Score {item.recommendation?.compositeScore ?? "-"}
                </p>
              </button>
            ))}
          </div>
        </aside>

        <section className="rounded-2xl border border-[#d8cfbc] bg-[#f8f4ea]/90 p-4 xl:p-5">
          {!selectedCase ? (
            <p className="text-[#5e5a52]">Select a pending case to review recommendations.</p>
          ) : (
            <>
              <h2 className="text-3xl font-semibold">Case {selectedCase.instanceId}</h2>
              <p className="mt-1 text-sm text-[#5e5a52]">P&C signals, reason codes, and suggested adjustments.</p>

              <div className="mt-4 grid gap-4 xl:grid-cols-[1.55fr_1fr]">
                <div className="space-y-4">
                  <div className="rounded-xl bg-[#efe7d6] p-4">
                    <h3 className="text-xl font-semibold">AI recommendation</h3>
                    <p className="mt-1 text-sm text-[#5e5a52]">
                      Eligibility: <strong>{recommendation?.eligibilityDecision || "refer"}</strong>
                    </p>
                    <p className="text-sm text-[#5e5a52]">
                      Composite score: <strong>{recommendation?.compositeScore ?? "-"}</strong>
                    </p>
                    <p className="mt-2 text-sm font-semibold">Reason codes</p>
                    <ul className="mt-1 space-y-1.5 pl-1 text-sm text-[#4a463f]">
                      {(recommendation?.reasonCodes || []).map((code) => (
                        <li key={code} className="rounded-md bg-[#f6f2e7] px-3 py-1.5">
                          <span>{formatReasonCode(code)}</span>
                          <span className="ml-2 text-xs text-[#8a8478]">{code}</span>
                        </li>
                      ))}
                    </ul>
                    <p className="mt-2 text-sm font-semibold">Evidence</p>
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-[#4a463f]">
                      {(recommendation?.evidence || []).map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="rounded-xl bg-white p-4">
                    <h3 className="text-xl font-semibold">Coverage and pricing suggestion</h3>
                    <div className="mt-2 grid gap-2 text-sm md:grid-cols-2">
                      <p className="rounded-lg bg-[#f6f2e7] p-2">Suggested limit: <strong>{formatCurrency(recommendation?.suggestedAdjustments?.limit)}</strong></p>
                      <p className="rounded-lg bg-[#f6f2e7] p-2">Suggested deductible: <strong>{formatCurrency(recommendation?.suggestedAdjustments?.deductible)}</strong></p>
                      <p className="rounded-lg bg-[#f6f2e7] p-2">Base premium: <strong>{formatCurrency(recommendation?.pricingIndication?.basePremium)}</strong></p>
                      <p className="rounded-lg bg-[#f6f2e7] p-2">Indicated premium: <strong>{formatCurrency(recommendation?.pricingIndication?.indicatedPremium)}</strong></p>
                      <p className="rounded-lg bg-[#f6f2e7] p-2 md:col-span-2">Risk multiplier: <strong>{recommendation?.pricingIndication?.riskMultiplier ?? "-"}</strong></p>
                    </div>
                  </div>

                  <div className="rounded-xl bg-white p-4">
                    <h3 className="text-xl font-semibold">Submitted intake summary</h3>
                    <div className="mt-2 grid gap-2 text-sm md:grid-cols-2">
                      {Object.entries(intake).map(([key, value]) => (
                        <p key={key} className="rounded-lg bg-[#f6f2e7] p-2">
                          {key}: <strong>{Array.isArray(value) ? value.join(", ") : String(value)}</strong>
                        </p>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-[#d8cfbc] bg-white/80 p-4 xl:sticky xl:top-4 xl:h-fit">
                  <label className="block text-sm font-semibold text-[#1f2a22]">Underwriter notes</label>
                  <textarea className="mt-2 h-32 w-full rounded-lg border border-[#c9bfa8] bg-white p-3 text-sm" value={notes} onChange={(e) => setNotes(e.target.value)} />

                  <div className="mt-4 grid gap-2">
                    <button disabled={!canDecide || submitting} onClick={() => decide("approve")} className="rounded-lg bg-emerald-600 px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">Approve</button>
                    <button disabled={!canDecide || submitting} onClick={() => decide("request_more_info")} className="rounded-lg bg-amber-600 px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">Request More Info</button>
                    <button disabled={!canDecide || submitting} onClick={() => decide("reject")} className="rounded-lg bg-rose-600 px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">Reject</button>
                    <Link href={`/cases/${selectedCase.instanceId}`} className="rounded-lg bg-[#e6deca] px-4 py-2 text-center font-semibold text-[#1f2a22]">Open Full Timeline</Link>
                  </div>

                  <div className="mt-5 border-t border-[#e2dac8] pt-4">
                    <h4 className="text-sm font-semibold text-[#1f2a22]">Case-grounded Q&A</h4>
                    <div className="mt-3 max-h-48 space-y-2 overflow-auto rounded-lg bg-[#f8f4ea] p-2">
                      {chatMessages.length === 0 && <p className="text-xs text-[#7a7368]">No messages yet.</p>}
                      {chatMessages.map((msg, index) => (
                        <div key={`${msg.role}-${index}`} className={`rounded-md p-2 text-xs ${msg.role === "user" ? "bg-[#e8f6f3] text-[#1f2a22]" : "bg-white text-[#4a463f]"}`}>
                          <p className="mb-1 font-semibold uppercase tracking-wide">{msg.role}</p>
                          <p className="whitespace-pre-wrap">{msg.text}</p>
                        </div>
                      ))}
                    </div>
                    <textarea className="mt-2 h-20 w-full rounded-lg border border-[#c9bfa8] bg-white p-2 text-sm" value={chatInput} onChange={(e) => setChatInput(e.target.value)} />
                    <button onClick={sendChatQuestion} disabled={chatLoading || !selectedId} className="mt-2 w-full rounded-lg bg-[#0f766e] px-3 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60">
                      {chatLoading ? "Thinking..." : "Ask AI"}
                    </button>
                  </div>
                </div>
              </div>

              <p className="mt-3 text-xs text-[#5e5a52]">{canDecide ? "This case is waiting for underwriter review." : "This case is no longer pending underwriter action."}</p>
            </>
          )}

          {error && <p className="mt-4 text-sm text-[#9a3412]">{error}</p>}
        </section>
      </div>
    </main>
  );
}
