import { NextResponse } from "next/server";

import type { ChatRequest, ChatResponse } from "@/lib/types";

type ChatFacility = ChatRequest["facilities"][number];
type ChatFacilityWithDistance = ChatFacility & { distanceKm: number };

type LocationPoint = {
  name: string;
  lat: number;
  lng: number;
};

const KNOWN_LOCATIONS: LocationPoint[] = [
  { name: "tema", lat: 5.6698, lng: 0.0166 },
  { name: "accra", lat: 5.6037, lng: -0.187 },
  { name: "tamale", lat: 9.407, lng: -0.853 },
  { name: "akatsi", lat: 6.115, lng: 0.803 },
];

const CSECTION_TERMS = ["c-section", "c section", "cesarean", "caesarean", "obstetric", "maternity"];
const OXYGEN_TERMS = ["oxygen", "lifesaving", "life saving", "ventilator", "icu"];
const INFECTIOUS_TERMS = ["infectious", "hiv", "aids", "disease", "art"];
const FOOT_SURGERY_TERMS = ["foot surgery", "feet surgery", "podiatry", "orthopedic", "orthopaedic", "ankle"];
const RISK_TERMS = ["risk", "risky", "high risk", "suspicious", "anomaly", "desert"];
const INGEST_TERMS = ["ingest", "upload", "dataset", "csv", "parse"];
const REFERRAL_TERMS = ["need", "referral", "route", "nearest", "near", "close", "anywhere", "urgent", "emergency", "surgery"];

function hasAnyTerm(message: string, terms: string[]): boolean {
  return terms.some((term) => message.includes(term));
}

function unique(values: string[]): string[] {
  return [...new Set(values)];
}

function toTitle(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function haversineKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const r = 6371;
  const toRadians = (value: number) => (value * Math.PI) / 180;
  const dLat = toRadians(lat2 - lat1);
  const dLng = toRadians(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRadians(lat1)) * Math.cos(toRadians(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * r * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function detectLocation(message: string, facilities: ChatFacility[]): LocationPoint | null {
  for (const location of KNOWN_LOCATIONS) {
    if (message.includes(location.name)) return location;
  }
  for (const facility of facilities) {
    const city = facility.city.trim().toLowerCase();
    if (city && message.includes(city)) {
      return { name: city, lat: facility.lat, lng: facility.lng };
    }
  }
  return null;
}

function isFootSurgeryCapable(facility: ChatFacility): boolean {
  const specialties = facility.specialties.map((specialty) => specialty.toLowerCase());
  if (specialties.some((specialty) => specialty.includes("orthopedic") || specialty.includes("podiatry"))) {
    return true;
  }
  if (specialties.some((specialty) => specialty.includes("generalsurgery"))) {
    return true;
  }
  return facility.facilityTypeId === "hospital" || facility.facilityTypeId === "clinic";
}

function isLikelyNoise(message: string): boolean {
  const normalized = message.trim();
  if (!normalized) return true;
  const tokens = normalized.split(/\s+/);
  const lettersOnly = normalized.replace(/[^a-z]/gi, "");
  const hasKnownIntent =
    hasAnyTerm(normalized, CSECTION_TERMS) ||
    hasAnyTerm(normalized, OXYGEN_TERMS) ||
    hasAnyTerm(normalized, INFECTIOUS_TERMS) ||
    hasAnyTerm(normalized, FOOT_SURGERY_TERMS) ||
    hasAnyTerm(normalized, RISK_TERMS) ||
    hasAnyTerm(normalized, INGEST_TERMS) ||
    hasAnyTerm(normalized, REFERRAL_TERMS);
  return !hasKnownIntent && tokens.length <= 2 && lettersOnly.length <= 6;
}

function deterministicFallback(params: {
  payload: ChatRequest;
  message: string;
  needsCSection: boolean;
  needsFootSurgery: boolean;
  needsInfectious: boolean;
  needsOxygen: boolean;
  asksRisk: boolean;
  asksIngest: boolean;
  location: LocationPoint | null;
  candidates: ChatFacility[] | ChatFacilityWithDistance[];
  reasoning: string[];
  callToAction: string[];
}): ChatResponse {
  const {
    needsCSection,
    needsFootSurgery,
    needsInfectious,
    needsOxygen,
    asksRisk,
    location,
    candidates,
    reasoning,
    callToAction,
  } = params;

  if (!candidates.length) {
    return {
      answer: "I could not find a strong facility match for that request in the current dataset.",
      reasoning: unique([
        ...reasoning,
        "No candidate facility passed the current capability + overlay + location constraints.",
      ]),
      callToAction: unique([
        ...callToAction,
        "Relax one filter (overlay or location) and retry.",
        "Trigger manual verification to fill capability gaps for this pathway.",
      ]).slice(0, 6),
    };
  }

  const topCandidates = candidates.slice(0, 3);
  const candidateList = topCandidates.map((facility) => `${facility.name} (${facility.city})`).join(", ");
  const mergedCallToAction = [...callToAction];
  if (topCandidates.length > 0) {
    mergedCallToAction.push(...topCandidates[0].callToAction.slice(0, 2));
  }
  if (mergedCallToAction.length === 0) {
    mergedCallToAction.push("Review evidence and verify high-acuity claims before referral routing.");
    mergedCallToAction.push("Generate a referral plan: stabilization center -> definitive care -> follow-up clinic.");
  }
  const intentLabel = needsCSection
    ? "emergency C-section"
    : needsFootSurgery
      ? "foot surgery"
      : needsInfectious
        ? "infectious-disease support"
        : needsOxygen
          ? "oxygen-supported care"
          : asksRisk
            ? "risk triage"
            : "referral planning";

  const locationLabel = location ? ` near ${toTitle(location.name)}` : "";
  return {
    answer: `Best current ${intentLabel} options${locationLabel}: ${candidateList}.`,
    reasoning: unique(reasoning),
    callToAction: unique(mergedCallToAction).slice(0, 6),
  };
}

async function callOpenAI(params: {
  question: string;
  selectedOverlay: string;
  location: LocationPoint | null;
  candidates: Array<ChatFacility | ChatFacilityWithDistance>;
}): Promise<ChatResponse> {
  const apiKey = process.env.OPENAI_API_KEY?.trim();
  if (!apiKey) {
    return {
      answer:
        "LLM chat is not enabled because OPENAI_API_KEY is not configured on the server. Set it and redeploy to activate agentic chat.",
      reasoning: [
        "This deployment can run in a deterministic mode without OpenAI.",
        "For the hackathon MVP agentic experience, OPENAI_API_KEY must be present at runtime.",
      ],
      callToAction: [
        "Set OPENAI_API_KEY in Vercel Production env vars for virtue-idp-explorer.",
        "Redeploy once so the serverless function picks up the new environment variable.",
      ],
    };
  }

  const model = process.env.OPENAI_MODEL?.trim() || "gpt-4o-mini";
  const baseUrl = process.env.OPENAI_BASE_URL?.trim() || "https://api.openai.com/v1";

  const input = {
    question: params.question,
    overlay: params.selectedOverlay,
    location: params.location,
    candidates: params.candidates.slice(0, 12),
  };

  const system = [
    "You are Virtue Planner Agent for NGO field ops.",
    "Goal: recommend referral options and next actions using ONLY the provided candidate facility evidence.",
    "Be conservative. If evidence is missing, say so and propose verification steps.",
    "Always include citations in reasoning bullets using the format (doc:anchor). Use snippets when helpful.",
    "Return STRICT JSON with keys: answer (string), reasoning (array of strings), callToAction (array of strings). No extra keys.",
    "Do not provide medical advice; provide coordination and verification guidance.",
  ].join("\n");

  const user = [
    "Planner question:",
    params.question,
    "",
    "Candidate facilities (JSON):",
    JSON.stringify(input, null, 2),
  ].join("\n");

  const response = await fetch(`${baseUrl}/chat/completions`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      model,
      temperature: 0.2,
      messages: [
        { role: "system", content: system },
        { role: "user", content: user },
      ],
      response_format: { type: "json_object" },
    }),
  });

  if (!response.ok) {
    const errorText = await response.text();
    return {
      answer: "Agent chat failed to reach OpenAI successfully.",
      reasoning: [
        `OpenAI request failed with status ${response.status}.`,
        errorText.slice(0, 500),
      ],
      callToAction: [
        "Confirm OPENAI_API_KEY is valid and has billing enabled.",
        "Try again with fewer facilities or a more specific question.",
      ],
    };
  }

  const data = (await response.json()) as {
    choices?: Array<{ message?: { content?: string } }>;
  };
  const content = data.choices?.[0]?.message?.content?.trim() || "";
  try {
    const parsed = JSON.parse(content) as ChatResponse;
    if (!parsed.answer || !Array.isArray(parsed.reasoning) || !Array.isArray(parsed.callToAction)) {
      throw new Error("Invalid JSON shape");
    }
    return {
      answer: String(parsed.answer),
      reasoning: parsed.reasoning.map((x) => String(x)).slice(0, 10),
      callToAction: parsed.callToAction.map((x) => String(x)).slice(0, 10),
    };
  } catch {
    return {
      answer: "Agent chat produced an invalid response format.",
      reasoning: [
        "The model did not return valid JSON despite JSON-mode request.",
        content.slice(0, 500),
      ],
      callToAction: [
        "Retry the request.",
        "If this persists, switch OPENAI_MODEL to a model that supports JSON mode.",
      ],
    };
  }
}

export async function POST(request: Request) {
  const payload = (await request.json()) as ChatRequest;
  const message = payload.message.toLowerCase().trim();

  if (isLikelyNoise(message)) {
    const response: ChatResponse = {
      answer:
        "I could not infer a clinical request from that input. Please include a care need and optional location.",
      reasoning: [
        "No recognizable care-intent terms were detected in the message.",
        "Planner responses are strongest when request includes capability + geography (for example: 'foot surgery near Tema').",
      ],
      callToAction: [
        "Try: 'Need emergency C-section near Accra with oxygen support'.",
        "Try: 'Need foot surgery near Tema and low-risk options'.",
      ],
    };
    return NextResponse.json(response);
  }

  const asksRisk = hasAnyTerm(message, RISK_TERMS);
  const asksIngest = hasAnyTerm(message, INGEST_TERMS);
  const needsCSection = hasAnyTerm(message, CSECTION_TERMS);
  const needsOxygen = hasAnyTerm(message, OXYGEN_TERMS);
  const needsInfectious = hasAnyTerm(message, INFECTIOUS_TERMS);
  const needsFootSurgery =
    hasAnyTerm(message, FOOT_SURGERY_TERMS) ||
    ((message.includes("foot") || message.includes("feet") || message.includes("ankle")) &&
      message.includes("surgery"));
  const location = detectLocation(message, payload.facilities);

  const reasoning: string[] = [];
  const callToAction: string[] = [];
  const highRisk = payload.facilities
    .filter((facility) => facility.riskScore >= 70)
    .sort((a, b) => b.riskScore - a.riskScore);

  let candidates = [...payload.facilities];
  if (payload.selectedOverlay === "csection") {
    candidates = candidates.filter((facility) => facility.hasCSection);
  } else if (payload.selectedOverlay === "oxygen") {
    candidates = candidates.filter((facility) => facility.hasOxygenSupply);
  } else if (payload.selectedOverlay === "infectious") {
    candidates = candidates.filter((facility) => facility.hasInfectiousDiseaseCapability);
  }
  if (payload.selectedOverlay !== "all") {
    reasoning.push(`Current map overlay '${payload.selectedOverlay}' was applied before ranking.`);
  }

  if (needsCSection) {
    candidates = candidates.filter((facility) => facility.hasCSection);
    const oxygenSupported = candidates.filter((facility) => facility.hasOxygenSupply);
    if (oxygenSupported.length > 0) candidates = oxygenSupported;
    reasoning.push(
      `Detected maternal/obstetric intent. ${candidates.length} facility(ies) match C-section with oxygen support.`,
    );
    callToAction.push("Use the highest verified oxygen-supported facility as stabilization + definitive care path.");
  }

  if (needsFootSurgery) {
    const footCandidates = candidates.filter((facility) => isFootSurgeryCapable(facility));
    if (footCandidates.length > 0) {
      candidates = footCandidates;
      reasoning.push(`${footCandidates.length} facility(ies) are plausible foot-surgery referral candidates in current data.`);
    } else {
      reasoning.push("No explicit orthopedic/podiatry specialty match was found; using nearest surgical-capable fallback facilities.");
      candidates = candidates.filter((facility) => facility.facilityTypeId === "hospital" || facility.facilityTypeId === "clinic");
    }
    callToAction.push("Verify specialty-procedure compatibility before scheduling referral.");
  }

  if (needsInfectious) {
    candidates = candidates.filter((facility) => facility.hasInfectiousDiseaseCapability);
    reasoning.push(`${candidates.length} facility(ies) indicate infectious-disease capability from extracted evidence.`);
    callToAction.push("Cross-check infectious disease readiness with supply chain and staffing before deployment.");
  }

  if (needsOxygen) {
    const oxygenReady = candidates.filter((facility) => facility.hasOxygenSupply);
    reasoning.push(`${oxygenReady.length} facility(ies) currently show oxygen-support signal in this snapshot.`);
    if (oxygenReady.length > 0) candidates = oxygenReady;
    callToAction.push("Run monthly voice verification for oxygen and backup power claims at high-risk sites.");
  }

  if (asksIngest) {
    reasoning.push("Use the upload panel to ingest CSV extracts. Records are mapped into capability flags and risk profiles.");
    callToAction.push("Upload latest extract, then re-check high-risk ranking and overlay filters.");
  }

  if (location) {
    candidates = candidates
      .map((facility) => ({
        ...facility,
        distanceKm: haversineKm(location.lat, location.lng, facility.lat, facility.lng),
      }))
      .sort((a, b) => a.distanceKm - b.distanceKm);
    reasoning.push(`Location filter applied near ${toTitle(location.name)}.`);
  } else {
    candidates = candidates.sort((a, b) => a.riskScore - b.riskScore);
  }

  if (asksRisk && !needsCSection && !needsFootSurgery && !needsInfectious) {
    if (highRisk.length > 0) {
      const top = highRisk[0];
      reasoning.push(`Highest current risk facility: ${top.name} (${top.city}) at score ${Math.round(top.riskScore)}.`);
      callToAction.push(...top.callToAction.slice(0, 2));
    } else {
      reasoning.push("No high-risk facilities detected in the current facility snapshot.");
    }
  }

  // Agentic mode: use OpenAI to synthesize recommendations with evidence-first citations.
  // If unavailable, fall back to deterministic summarization.
  const agentResponse = await callOpenAI({
    question: payload.message,
    selectedOverlay: payload.selectedOverlay,
    location,
    candidates,
  }).catch(() => null);

  if (!agentResponse) {
    return NextResponse.json(
      deterministicFallback({
        payload,
        message,
        needsCSection,
        needsFootSurgery,
        needsInfectious,
        needsOxygen,
        asksRisk,
        asksIngest,
        location,
        candidates,
        reasoning,
        callToAction,
      }),
    );
  }

  // Preserve some local guardrail reasoning in addition to LLM output.
  const merged: ChatResponse = {
    answer: agentResponse.answer,
    reasoning: unique([...reasoning, ...agentResponse.reasoning]).slice(0, 10),
    callToAction: unique([...callToAction, ...agentResponse.callToAction]).slice(0, 8),
  };
  return NextResponse.json(merged);
}
