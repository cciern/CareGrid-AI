"use client";

import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import Papa from "papaparse";

import { ChatPanel } from "@/components/chat-panel";
import { computeRiskFromClaims, matchesOverlay, riskColor, riskLabel } from "@/lib/risk";
import { SAMPLE_FACILITIES } from "@/lib/sample-data";
import type { FacilityRecord, OverlayKey, ReviewStatus } from "@/lib/types";

const MapPanel = dynamic(() => import("@/components/map-panel").then((mod) => mod.MapPanel), {
  ssr: false,
});
const RiskChartPanel = dynamic(() => import("@/components/risk-chart").then((mod) => mod.RiskChart), {
  ssr: false,
});

const OVERLAYS: Array<{ key: OverlayKey; label: string }> = [
  { key: "all", label: "All capabilities" },
  { key: "csection", label: "C-section readiness" },
  { key: "oxygen", label: "Oxygen supply" },
  { key: "infectious", label: "Infectious disease" },
];

function countStatuses(claims: FacilityRecord["claims"]) {
  return {
    verified: claims.filter((claim) => claim.reviewStatus === "Verified").length,
    unreviewed: claims.filter((claim) => claim.reviewStatus === "Unreviewed").length,
    disputed: claims.filter((claim) => claim.reviewStatus === "Disputed").length,
  };
}

function parseBoolean(value: string | undefined, fallback = false): boolean {
  if (!value) return fallback;
  return ["yes", "true", "1", "y"].includes(value.trim().toLowerCase());
}

function hashCoordinate(input: string, offset: number): number {
  let hash = 0;
  for (let i = 0; i < input.length; i += 1) hash = (hash * 31 + input.charCodeAt(i)) % 100000;
  return offset + (hash % 700) / 1000;
}

function mapCsvRowsToFacilities(rows: Record<string, string>[]): FacilityRecord[] {
  return rows.map((row, index) => {
    const name = row.name || row.facility_name || `Facility ${index + 1}`;
    const city = row.address_city || row.city || "Unknown";
    const country = row.address_country || row.country || "Ghana";

    const claims: FacilityRecord["claims"] = [
      ...(row.procedure ? row.procedure.split("|").map((x) => x.trim()).filter(Boolean) : []),
      ...(row.equipment ? row.equipment.split("|").map((x) => x.trim()).filter(Boolean) : []),
      ...(row.capability ? row.capability.split("|").map((x) => x.trim()).filter(Boolean) : []),
    ].map((text, claimIndex) => {
      const claimType: FacilityRecord["claims"][number]["type"] =
        claimIndex % 3 === 0 ? "procedure" : claimIndex % 3 === 1 ? "equipment" : "capability";
      return {
        id: `${name}-claim-${claimIndex}`,
        type: claimType,
        text,
        confidence: "Medium",
        reviewStatus: "Unreviewed",
        citation: {
          document: row.source_document || row.source_url || "uploaded_extract.csv",
          snippet: text,
          anchor: row.source_anchor || `row:${index + 2}`,
        },
      };
    });

    const hasCSection = parseBoolean(row.has_csection, /c.?section|cesarean/i.test(row.procedure || row.capability || ""));
    const hasOxygenSupply = parseBoolean(row.has_oxygen_supply, /oxygen/i.test(row.equipment || row.capability || ""));
    const hasInfectiousDiseaseCapability = parseBoolean(
      row.has_infectious_disease_capability,
      /infectious|hiv|aids|art/i.test(row.capability || row.specialties || ""),
    );

    const verificationSummary = countStatuses(claims);
    const riskScore =
      Number(row.risk_score) ||
      computeRiskFromClaims({
        hasCSection,
        hasOxygenSupply,
        hasInfectiousDiseaseCapability,
        disputedClaims: verificationSummary.disputed,
        unreviewedClaims: verificationSummary.unreviewed,
      });

    return {
      id: row.unique_id || `uploaded-${index + 1}`,
      name,
      city,
      country,
      lat: Number(row.lat || row.latitude) || hashCoordinate(`${name}-${city}`, 5.4),
      lng: Number(row.lng || row.longitude) || -hashCoordinate(`${city}-${name}`, 0.2),
      facilityTypeId: (row.facilityTypeId as FacilityRecord["facilityTypeId"]) || "hospital",
      operatorTypeId: (row.operatorTypeId as FacilityRecord["operatorTypeId"]) || "public",
      specialties: (row.specialties || "").split("|").map((x) => x.trim()).filter(Boolean),
      hasCSection,
      hasOxygenSupply,
      hasInfectiousDiseaseCapability,
      riskScore,
      riskReasoning: [
        "Imported from uploaded dataset and recalculated using risk model.",
        hasOxygenSupply ? "Oxygen evidence detected." : "No clear oxygen evidence detected.",
      ],
      callToAction: [
        "Review top-risk claims and verify high-acuity capabilities.",
        "Use planner flow: stabilization -> definitive care -> follow-up.",
      ],
      claims,
      verificationSummary,
    };
  });
}

export default function HomePage() {
  const [facilities, setFacilities] = useState<FacilityRecord[]>(SAMPLE_FACILITIES);
  const [selectedOverlay, setSelectedOverlay] = useState<OverlayKey>("all");
  const [selectedFacilityId, setSelectedFacilityId] = useState<string | null>(SAMPLE_FACILITIES[0]?.id ?? null);
  const [voiceLoading, setVoiceLoading] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voiceAudioUrl, setVoiceAudioUrl] = useState<string | null>(null);

  const filteredFacilities = useMemo(
    () => facilities.filter((facility) => matchesOverlay(facility, selectedOverlay)),
    [facilities, selectedOverlay],
  );

  const selectedFacility = useMemo(
    () => facilities.find((facility) => facility.id === selectedFacilityId) ?? filteredFacilities[0] ?? null,
    [facilities, selectedFacilityId, filteredFacilities],
  );

  const summary = useMemo(() => {
    const high = facilities.filter((facility) => facility.riskScore >= 70).length;
    const medium = facilities.filter((facility) => facility.riskScore >= 40 && facility.riskScore < 70).length;
    const low = facilities.length - high - medium;
    return { high, medium, low };
  }, [facilities]);

  const updateClaimStatus = (facilityId: string, claimId: string, nextStatus: ReviewStatus) => {
    setFacilities((prev) =>
      prev.map((facility) => {
        if (facility.id !== facilityId) return facility;
        const claims = facility.claims.map((claim) =>
          claim.id === claimId ? { ...claim, reviewStatus: nextStatus } : claim,
        );
        const verificationSummary = countStatuses(claims);
        const riskScore = computeRiskFromClaims({
          hasCSection: facility.hasCSection,
          hasOxygenSupply: facility.hasOxygenSupply,
          hasInfectiousDiseaseCapability: facility.hasInfectiousDiseaseCapability,
          disputedClaims: verificationSummary.disputed,
          unreviewedClaims: verificationSummary.unreviewed,
        });
        return {
          ...facility,
          claims,
          verificationSummary,
          riskScore,
          riskReasoning: [
            "Risk score auto-recomputed after claim review update.",
            facility.hasOxygenSupply ? "Oxygen support evidence present." : "Oxygen evidence missing or weak.",
          ],
        };
      }),
    );
  };

  const onUploadCsv = (file: File) => {
    Papa.parse<Record<string, string>>(file, {
      header: true,
      skipEmptyLines: true,
      complete: (results) => {
        const mapped = mapCsvRowsToFacilities(results.data);
        if (mapped.length > 0) {
          setFacilities(mapped);
          setSelectedFacilityId(mapped[0].id);
        }
      },
    });
  };

  const generateVoiceBriefing = async () => {
    if (!selectedFacility) return;
    setVoiceLoading(true);
    setVoiceError(null);
    if (voiceAudioUrl) {
      URL.revokeObjectURL(voiceAudioUrl);
      setVoiceAudioUrl(null);
    }

    const briefing = [
      `Facility briefing for ${selectedFacility.name}, ${selectedFacility.city}, ${selectedFacility.country}.`,
      `Current risk score is ${Math.round(selectedFacility.riskScore)}, ${riskLabel(selectedFacility.riskScore)} risk.`,
      `Top reasoning: ${selectedFacility.riskReasoning.slice(0, 2).join(" ")}`,
      `Recommended next steps: ${selectedFacility.callToAction.slice(0, 2).join(" ")}`,
    ].join(" ");

    try {
      const response = await fetch("/api/voice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: briefing }),
      });

      if (!response.ok) {
        let errorMessage = "Voice generation failed";
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
          const err = (await response.json()) as { error?: string; detail?: string };
          errorMessage = err.error || err.detail || errorMessage;
        } else {
          const errText = await response.text();
          if (errText.trim()) errorMessage = errText;
        }
        throw new Error(errorMessage);
      }

      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      setVoiceAudioUrl(objectUrl);
    } catch (error) {
      setVoiceError(error instanceof Error ? error.message : "Voice generation failed");
    } finally {
      setVoiceLoading(false);
    }
  };

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6 lg:px-8">
        <header className="mb-6 rounded-2xl bg-gradient-to-r from-emerald-700 to-teal-700 p-6 text-white shadow-lg">
          <p className="text-xs font-semibold uppercase tracking-widest text-emerald-100">Virtue Foundation</p>
          <h1 className="mt-1 text-3xl font-bold tracking-tight">Virtue IDP Explorer</h1>
          <p className="mt-2 max-w-3xl text-sm text-emerald-100">
            Evidence-first planner workspace for facility capability verification, risk-driven triage, and referral coordination.
          </p>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl bg-white/10 p-3">
              <p className="text-xs text-emerald-100">Facilities</p>
              <p className="text-2xl font-semibold">{facilities.length}</p>
            </div>
            <div className="rounded-xl bg-white/10 p-3">
              <p className="text-xs text-emerald-100">High Risk</p>
              <p className="text-2xl font-semibold">{summary.high}</p>
            </div>
            <div className="rounded-xl bg-white/10 p-3">
              <p className="text-xs text-emerald-100">Medium Risk</p>
              <p className="text-2xl font-semibold">{summary.medium}</p>
            </div>
            <div className="rounded-xl bg-white/10 p-3">
              <p className="text-xs text-emerald-100">Low Risk</p>
              <p className="text-2xl font-semibold">{summary.low}</p>
            </div>
          </div>
        </header>

        <section className="mb-6 grid gap-4 lg:grid-cols-[280px_1fr_380px]">
          <aside className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div>
              <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">Overlay Filters</h2>
              <div className="mt-2 space-y-2">
                {OVERLAYS.map((overlay) => (
                  <label key={overlay.key} className="flex cursor-pointer items-center gap-2 text-sm">
                    <input
                      type="radio"
                      name="overlay"
                      checked={selectedOverlay === overlay.key}
                      onChange={() => setSelectedOverlay(overlay.key)}
                    />
                    {overlay.label}
                  </label>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-dashed border-slate-300 p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">Ingest Data</p>
              <p className="mt-1 text-xs text-slate-500">
                Upload CSV with facility fields (name, city, capability, procedure, equipment, risk_score).
              </p>
              <input
                type="file"
                accept=".csv"
                className="mt-3 block w-full text-xs"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) onUploadCsv(file);
                }}
              />
            </div>

            <div>
              <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-700">Facility List</h2>
              <div className="mt-2 max-h-[230px] space-y-2 overflow-y-auto pr-1">
                {filteredFacilities.map((facility) => (
                  <button
                    key={facility.id}
                    type="button"
                    onClick={() => setSelectedFacilityId(facility.id)}
                    className={`w-full rounded-xl border p-2 text-left text-sm transition ${
                      selectedFacility?.id === facility.id
                        ? "border-emerald-500 bg-emerald-50"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <p className="font-semibold text-slate-800">{facility.name}</p>
                    <p className="text-xs text-slate-500">
                      {facility.city}, {facility.country}
                    </p>
                    <div className="mt-1 flex items-center gap-2 text-xs">
                      <span
                        className="inline-flex rounded-full px-2 py-0.5 font-semibold text-white"
                        style={{ backgroundColor: riskColor(facility.riskScore) }}
                      >
                        {riskLabel(facility.riskScore)} {Math.round(facility.riskScore)}
                      </span>
                      <span className="text-slate-500">
                        V:{facility.verificationSummary.verified} U:{facility.verificationSummary.unreviewed} D:{facility.verificationSummary.disputed}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          </aside>

          <div className="space-y-4">
            <MapPanel
              facilities={facilities}
              selectedOverlay={selectedOverlay}
              selectedFacilityId={selectedFacility?.id ?? null}
              onSelectFacility={setSelectedFacilityId}
            />
            <RiskChartPanel facilities={facilities} />
          </div>

          <ChatPanel facilities={facilities} selectedOverlay={selectedOverlay} />
        </section>

        {selectedFacility && (
          <section className="grid gap-4 lg:grid-cols-[1.1fr_1fr]">
            <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <header className="mb-3 flex items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">{selectedFacility.name}</h2>
                  <p className="text-sm text-slate-600">
                    {selectedFacility.city}, {selectedFacility.country} · {selectedFacility.facilityTypeId} · {selectedFacility.operatorTypeId}
                  </p>
                </div>
                <span
                  className="rounded-full px-3 py-1 text-xs font-semibold text-white"
                  style={{ backgroundColor: riskColor(selectedFacility.riskScore) }}
                >
                  Risk {Math.round(selectedFacility.riskScore)} ({riskLabel(selectedFacility.riskScore)})
                </span>
              </header>

              <div className="mb-3 grid gap-2 sm:grid-cols-3">
                <div className="rounded-xl bg-slate-100 p-2 text-xs">
                  <p className="font-semibold text-slate-700">C-section</p>
                  <p>{selectedFacility.hasCSection ? "Supported" : "Not found"}</p>
                </div>
                <div className="rounded-xl bg-slate-100 p-2 text-xs">
                  <p className="font-semibold text-slate-700">Oxygen Supply</p>
                  <p>{selectedFacility.hasOxygenSupply ? "Supported" : "Gap / Unverified"}</p>
                </div>
                <div className="rounded-xl bg-slate-100 p-2 text-xs">
                  <p className="font-semibold text-slate-700">Infectious Disease</p>
                  <p>{selectedFacility.hasInfectiousDiseaseCapability ? "Supported" : "Not found"}</p>
                </div>
              </div>

              <div className="mb-4">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-700">Reasoning (Why this risk score)</h3>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
                  {selectedFacility.riskReasoning.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
              </div>

              <div>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-700">Call to Action</h3>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-800">
                  {selectedFacility.callToAction.map((action) => (
                    <li key={action}>{action}</li>
                  ))}
                </ul>
              </div>

              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-700">Voice Briefing (ElevenLabs)</p>
                <p className="mt-1 text-xs text-slate-600">
                  Generates a quick spoken summary for field teams using current risk reasoning and call-to-action.
                </p>
                <button
                  type="button"
                  onClick={() => void generateVoiceBriefing()}
                  disabled={voiceLoading}
                  className="mt-2 rounded-lg bg-teal-700 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
                >
                  {voiceLoading ? "Generating..." : "Generate Voice Briefing"}
                </button>
                {voiceError && <p className="mt-2 text-xs text-rose-700">{voiceError}</p>}
                {voiceAudioUrl && (
                  <audio className="mt-3 w-full" controls src={voiceAudioUrl}>
                    <track kind="captions" />
                  </audio>
                )}
              </div>
            </article>

            <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <h3 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-700">Evidence-first Claims</h3>
              <div className="max-h-[500px] space-y-3 overflow-y-auto pr-1">
                {selectedFacility.claims.map((claim) => (
                  <div key={claim.id} className="rounded-xl border border-slate-200 p-3">
                    <div className="mb-1 flex items-center gap-2 text-xs text-slate-600">
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-semibold uppercase">{claim.type}</span>
                      <span>Confidence: {claim.confidence}</span>
                      <span>Status: {claim.reviewStatus}</span>
                    </div>
                    <p className="text-sm text-slate-800">{claim.text}</p>
                    <details className="mt-2 rounded-lg bg-slate-50 p-2 text-xs text-slate-600">
                      <summary className="cursor-pointer font-semibold text-slate-700">View citation</summary>
                      <p className="mt-1">{claim.citation.document}</p>
                      <p>{claim.citation.anchor}</p>
                      <p className="mt-1 italic">“{claim.citation.snippet}”</p>
                    </details>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs">
                      <button
                        type="button"
                        onClick={() => updateClaimStatus(selectedFacility.id, claim.id, "Verified")}
                        className="rounded bg-emerald-100 px-2 py-1 font-semibold text-emerald-900"
                      >
                        Verify
                      </button>
                      <button
                        type="button"
                        onClick={() => updateClaimStatus(selectedFacility.id, claim.id, "Disputed")}
                        className="rounded bg-rose-100 px-2 py-1 font-semibold text-rose-900"
                      >
                        Dispute
                      </button>
                      <button
                        type="button"
                        onClick={() => updateClaimStatus(selectedFacility.id, claim.id, "Unreviewed")}
                        className="rounded bg-slate-200 px-2 py-1 font-semibold text-slate-800"
                      >
                        Reset
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </article>
          </section>
        )}
      </div>
    </main>
  );
}
