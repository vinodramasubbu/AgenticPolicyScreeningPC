"use client";

import { FormEvent, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { PcIntakePayload, startCase, startCaseFromPdf } from "@/lib/api";

type IntakeFormValues = PcIntakePayload & {
  endorsementsCsv: string;
  exclusionsCsv: string;
};

const STATES = ["AZ", "CA", "CO", "FL", "GA", "IL", "MD", "NC", "NJ", "NV", "NY", "OH", "PA", "SC", "TX", "VA", "WA"];

const initialValues: IntakeFormValues = {
  applicantName: "",
  lineOfBusiness: "homeowners",
  state: "TX",
  propertyAddress: "",
  occupancyType: "owner_occupied",
  constructionType: "frame",
  yearBuilt: 2008,
  squareFeet: 2200,
  protectionClass: 4,
  distanceToCoastMiles: 42,
  priorLossCount5y: 0,
  priorLossAmount5y: 0,
  requestedLimit: 600000,
  deductible: 2500,
  creditBand: "good",
  replacementCostEstimate: 575000,
  hasPriorPolicyCancellation: false,
  hasOpenSiuCase: false,
  businessType: "",
  vehicleYear: 2022,
  driverAge: 39,
  endorsementsRequested: [],
  exclusionsDeclared: [],
  endorsementsCsv: "water_backup, ordinance_or_law",
  exclusionsCsv: "flood"
};

function toPayload(form: IntakeFormValues): PcIntakePayload {
  const endorsements = form.endorsementsCsv
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const exclusions = form.exclusionsCsv
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

  return {
    applicantName: form.applicantName,
    lineOfBusiness: form.lineOfBusiness,
    state: form.state,
    propertyAddress: form.propertyAddress,
    occupancyType: form.occupancyType,
    constructionType: form.constructionType,
    yearBuilt: form.yearBuilt,
    squareFeet: form.squareFeet,
    protectionClass: form.protectionClass,
    distanceToCoastMiles: form.distanceToCoastMiles,
    priorLossCount5y: form.priorLossCount5y,
    priorLossAmount5y: form.priorLossAmount5y,
    requestedLimit: form.requestedLimit,
    deductible: form.deductible,
    creditBand: form.creditBand,
    endorsementsRequested: endorsements,
    exclusionsDeclared: exclusions,
    replacementCostEstimate: form.replacementCostEstimate,
    hasPriorPolicyCancellation: form.hasPriorPolicyCancellation,
    hasOpenSiuCase: form.hasOpenSiuCase,
    businessType: form.lineOfBusiness === "commercial_property" ? form.businessType || undefined : undefined,
    vehicleYear: form.lineOfBusiness === "personal_auto" ? form.vehicleYear : undefined,
    driverAge: form.lineOfBusiness === "personal_auto" ? form.driverAge : undefined
  };
}

export default function IntakePage() {
  const [form, setForm] = useState<IntakeFormValues>(initialValues);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [pdfSubmitting, setPdfSubmitting] = useState(false);
  const router = useRouter();

  const rateHint = useMemo(() => {
    const ratio = form.requestedLimit > 0 ? form.deductible / form.requestedLimit : 0;
    if (ratio < 0.004) return "Low deductible ratio may increase referral likelihood.";
    if (ratio > 0.05) return "High deductible ratio may reduce indicated premium.";
    return "Deductible ratio is in a typical underwriting band.";
  }, [form.requestedLimit, form.deductible]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);

    try {
      const payload = toPayload(form);
      const { instanceId } = await startCase(payload);
      router.push(`/cases/${instanceId}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unknown error");
    } finally {
      setSubmitting(false);
    }
  }

  async function onPdfSubmit(event: FormEvent) {
    event.preventDefault();
    if (!pdfFile) {
      setError("Select a PDF file first.");
      return;
    }

    setPdfSubmitting(true);
    setError(null);
    try {
      const { instanceId } = await startCaseFromPdf(pdfFile);
      router.push(`/cases/${instanceId}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "PDF submission failed");
    } finally {
      setPdfSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-[1440px] flex-col px-4 py-4 lg:px-8 lg:py-6">
      <div className="mb-5 flex gap-2">
        <Link href="/" className="rounded-full bg-[#0f766e] px-4 py-2 text-sm font-semibold text-white">
          P&C Intake
        </Link>
        <Link href="/underwriter" className="rounded-full bg-[#e6deca] px-4 py-2 text-sm font-semibold text-[#1f2a22]">
          Underwriter Queue
        </Link>
      </div>

      <section className="rounded-3xl border border-[#d8cfbc] bg-[#f8f4ea]/90 p-5 shadow-xl lg:p-6">
        <p className="text-sm uppercase tracking-[0.2em] text-[#0f766e]">Durable P&C Screening Workflow</p>
        <h1 className="mt-3 text-4xl font-semibold leading-tight">Property and Casualty Policy Intake</h1>
        <p className="mt-3 max-w-3xl text-[#5e5a52]">
          Submit risk data directly or upload a P&C intake PDF. Durable Functions orchestrates multi-agent screening,
          then pauses for underwriter review with case-level explainability.
        </p>

        <form onSubmit={onPdfSubmit} className="mt-5 rounded-xl border border-dashed border-[#c9bfa8] bg-white p-4">
          <h2 className="text-lg font-semibold">Start from PDF intake</h2>
          <p className="mt-1 text-sm text-[#5e5a52]">Upload a single PDF containing the applicant and risk details.</p>
          <div className="mt-3 flex flex-col gap-2 md:flex-row md:items-center">
            <input
              type="file"
              accept="application/pdf"
              onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
              className="w-full rounded-lg border border-[#c9bfa8] bg-white p-2"
            />
            <button
              type="submit"
              disabled={pdfSubmitting}
              className="rounded-lg bg-[#0f766e] px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60"
            >
              {pdfSubmitting ? "Parsing PDF..." : "Upload PDF and Start"}
            </button>
          </div>
        </form>

        <form className="mt-6 grid gap-3 md:grid-cols-2 xl:grid-cols-4" onSubmit={onSubmit}>
          <label className="flex flex-col gap-1">
            Applicant name
            <input className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.applicantName} onChange={(e) => setForm((v) => ({ ...v, applicantName: e.target.value }))} required />
          </label>

          <label className="flex flex-col gap-1">
            Line of business
            <select className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.lineOfBusiness} onChange={(e) => setForm((v) => ({ ...v, lineOfBusiness: e.target.value as PcIntakePayload["lineOfBusiness"] }))}>
              <option value="homeowners">Homeowners</option>
              <option value="personal_auto">Personal Auto</option>
              <option value="commercial_property">Commercial Property</option>
            </select>
          </label>

          <label className="flex flex-col gap-1">
            State
            <select className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.state} onChange={(e) => setForm((v) => ({ ...v, state: e.target.value }))}>
              {STATES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1">
            Credit band
            <select className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.creditBand} onChange={(e) => setForm((v) => ({ ...v, creditBand: e.target.value as PcIntakePayload["creditBand"] }))}>
              <option value="excellent">Excellent</option>
              <option value="good">Good</option>
              <option value="fair">Fair</option>
              <option value="poor">Poor</option>
            </select>
          </label>

          <label className="md:col-span-2 xl:col-span-4 flex flex-col gap-1">
            Property address
            <input className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.propertyAddress} onChange={(e) => setForm((v) => ({ ...v, propertyAddress: e.target.value }))} required />
          </label>

          <label className="flex flex-col gap-1">Occupancy type
            <select className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.occupancyType} onChange={(e) => setForm((v) => ({ ...v, occupancyType: e.target.value as PcIntakePayload["occupancyType"] }))}>
              <option value="owner_occupied">Owner Occupied</option>
              <option value="tenant_occupied">Tenant Occupied</option>
              <option value="vacant">Vacant</option>
              <option value="commercial">Commercial</option>
            </select>
          </label>

          <label className="flex flex-col gap-1">Construction type
            <select className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.constructionType} onChange={(e) => setForm((v) => ({ ...v, constructionType: e.target.value as PcIntakePayload["constructionType"] }))}>
              <option value="frame">Frame</option>
              <option value="masonry">Masonry</option>
              <option value="steel">Steel</option>
              <option value="mixed">Mixed</option>
            </select>
          </label>

          <label className="flex flex-col gap-1">Year built
            <input type="number" min={1850} max={2099} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.yearBuilt} onChange={(e) => setForm((v) => ({ ...v, yearBuilt: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Square feet
            <input type="number" min={300} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.squareFeet} onChange={(e) => setForm((v) => ({ ...v, squareFeet: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Protection class (1-10)
            <input type="number" min={1} max={10} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.protectionClass} onChange={(e) => setForm((v) => ({ ...v, protectionClass: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Distance to coast (miles)
            <input type="number" min={0} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.distanceToCoastMiles} onChange={(e) => setForm((v) => ({ ...v, distanceToCoastMiles: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Prior loss count (5y)
            <input type="number" min={0} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.priorLossCount5y} onChange={(e) => setForm((v) => ({ ...v, priorLossCount5y: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Prior loss amount (5y)
            <input type="number" min={0} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.priorLossAmount5y} onChange={(e) => setForm((v) => ({ ...v, priorLossAmount5y: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Requested limit
            <input type="number" min={25000} step={1000} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.requestedLimit} onChange={(e) => setForm((v) => ({ ...v, requestedLimit: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Deductible
            <input type="number" min={250} step={250} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.deductible} onChange={(e) => setForm((v) => ({ ...v, deductible: Number(e.target.value) }))} />
          </label>

          <label className="flex flex-col gap-1">Replacement cost estimate
            <input type="number" min={10000} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.replacementCostEstimate ?? 0} onChange={(e) => setForm((v) => ({ ...v, replacementCostEstimate: Number(e.target.value) }))} />
          </label>

          <label className="md:col-span-2 xl:col-span-2 flex flex-col gap-1">Requested endorsements (comma separated)
            <input className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.endorsementsCsv} onChange={(e) => setForm((v) => ({ ...v, endorsementsCsv: e.target.value }))} />
          </label>

          <label className="md:col-span-2 xl:col-span-2 flex flex-col gap-1">Declared exclusions (comma separated)
            <input className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.exclusionsCsv} onChange={(e) => setForm((v) => ({ ...v, exclusionsCsv: e.target.value }))} />
          </label>

          {form.lineOfBusiness === "commercial_property" && (
            <label className="md:col-span-2 xl:col-span-2 flex flex-col gap-1">Business type
              <input className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.businessType || ""} onChange={(e) => setForm((v) => ({ ...v, businessType: e.target.value }))} />
            </label>
          )}

          {form.lineOfBusiness === "personal_auto" && (
            <>
              <label className="flex flex-col gap-1">Vehicle year
                <input type="number" min={1980} max={2099} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.vehicleYear ?? 2022} onChange={(e) => setForm((v) => ({ ...v, vehicleYear: Number(e.target.value) }))} />
              </label>
              <label className="flex flex-col gap-1">Driver age
                <input type="number" min={16} max={100} className="rounded-lg border border-[#c9bfa8] bg-white p-3" value={form.driverAge ?? 35} onChange={(e) => setForm((v) => ({ ...v, driverAge: Number(e.target.value) }))} />
              </label>
            </>
          )}

          <label className="xl:col-span-2 flex items-center gap-2 rounded-lg bg-[#efe7d6] p-3">
            <input type="checkbox" checked={Boolean(form.hasPriorPolicyCancellation)} onChange={(e) => setForm((v) => ({ ...v, hasPriorPolicyCancellation: e.target.checked }))} />
            Prior policy cancellation recorded
          </label>

          <label className="xl:col-span-2 flex items-center gap-2 rounded-lg bg-[#efe7d6] p-3">
            <input type="checkbox" checked={Boolean(form.hasOpenSiuCase)} onChange={(e) => setForm((v) => ({ ...v, hasOpenSiuCase: e.target.checked }))} />
            Open SIU case marker
          </label>

          <div className="xl:col-span-4 rounded-lg bg-[#f2ebda] p-3 text-sm text-[#5e5a52]">{rateHint}</div>

          <div className="xl:col-span-4 mt-1 flex items-center gap-3">
            <button type="submit" disabled={submitting} className="rounded-lg bg-[#0f766e] px-5 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60">
              {submitting ? "Submitting..." : "Start P&C Screening"}
            </button>
            {error && <p className="text-sm text-[#9a3412]">{error}</p>}
          </div>
        </form>
      </section>
    </main>
  );
}
