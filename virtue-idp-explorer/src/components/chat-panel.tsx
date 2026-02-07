"use client";

import { useState } from "react";

import { matchesOverlay } from "@/lib/risk";
import type { ChatResponse, FacilityRecord, OverlayKey } from "@/lib/types";

type ChatMessage = {
  role: "user" | "assistant";
  text: string;
  reasoning?: string[];
  callToAction?: string[];
};

type ChatPanelProps = {
  facilities: FacilityRecord[];
  selectedOverlay: OverlayKey;
};

const defaultAssistantMessage: ChatMessage = {
  role: "assistant",
  text: "Ask me for referral priorities, risky facilities, or next steps for Virtue Foundation.",
};

const KNOWN_LOCATIONS: Array<{ name: string; lat: number; lng: number }> = [
  { name: "tema", lat: 5.6698, lng: 0.0166 },
  { name: "accra", lat: 5.6037, lng: -0.187 },
  { name: "tamale", lat: 9.407, lng: -0.853 },
  { name: "akatsi", lat: 6.115, lng: 0.803 },
];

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

function detectLocation(message: string) {
  for (const location of KNOWN_LOCATIONS) {
    if (message.includes(location.name)) return location;
  }
  return null;
}

function hasAny(message: string, terms: string[]): boolean {
  return terms.some((term) => message.includes(term));
}

function selectFacilitiesForChat(
  facilities: FacilityRecord[],
  selectedOverlay: OverlayKey,
  message: string,
): FacilityRecord[] {
  const lower = message.toLowerCase();
  const location = detectLocation(lower);
  const asksRisk = hasAny(lower, ["risk", "risky", "suspicious", "anomaly", "desert"]);
  const needsCSection = hasAny(lower, ["c-section", "c section", "cesarean", "caesarean", "obstetric", "maternity"]);
  const needsOxygen = hasAny(lower, ["oxygen", "ventilator", "icu", "lifesaving", "life saving"]);
  const needsInfectious = hasAny(lower, ["infectious", "hiv", "aids", "art"]);
  const needsFootSurgery =
    hasAny(lower, ["foot surgery", "feet surgery", "podiatry", "orthopedic", "orthopaedic", "ankle"]) ||
    ((lower.includes("foot") || lower.includes("feet") || lower.includes("ankle")) && lower.includes("surgery"));

  let candidates = facilities.filter((facility) => matchesOverlay(facility, selectedOverlay));

  if (needsCSection) candidates = candidates.filter((facility) => facility.hasCSection);
  if (needsOxygen) candidates = candidates.filter((facility) => facility.hasOxygenSupply);
  if (needsInfectious) candidates = candidates.filter((facility) => facility.hasInfectiousDiseaseCapability);
  if (needsFootSurgery) {
    candidates = candidates.filter((facility) => facility.facilityTypeId !== "dentist" && facility.facilityTypeId !== "pharmacy");
  }

  if (location) {
    candidates = [...candidates].sort(
      (a, b) => haversineKm(location.lat, location.lng, a.lat, a.lng) - haversineKm(location.lat, location.lng, b.lat, b.lng),
    );
  } else if (asksRisk) {
    candidates = [...candidates].sort((a, b) => b.riskScore - a.riskScore);
  } else {
    candidates = [...candidates].sort((a, b) => a.riskScore - b.riskScore);
  }

  return candidates.slice(0, 60);
}

export function ChatPanel({ facilities, selectedOverlay }: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([defaultAssistantMessage]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  const onSend = async () => {
    const text = input.trim();
    if (!text || loading) return;

    setLoading(true);
    setInput("");
    setMessages((prev) => [...prev, { role: "user", text }]);

    try {
      const facilitiesForChat = selectFacilitiesForChat(facilities, selectedOverlay, text);
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          selectedOverlay,
          facilities: facilitiesForChat.map((facility) => ({
            id: facility.id,
            name: facility.name,
            city: facility.city,
            country: facility.country,
            lat: facility.lat,
            lng: facility.lng,
            facilityTypeId: facility.facilityTypeId,
            specialties: facility.specialties,
            riskScore: facility.riskScore,
            hasCSection: facility.hasCSection,
            hasOxygenSupply: facility.hasOxygenSupply,
            hasInfectiousDiseaseCapability: facility.hasInfectiousDiseaseCapability,
            callToAction: facility.callToAction,
            claims: facility.claims.slice(0, 8),
          })),
        }),
      });

      const data = (await response.json()) as ChatResponse;
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: data.answer,
          reasoning: data.reasoning,
          callToAction: data.callToAction,
        },
      ]);
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: "I could not process that request. Try again with a facility, capability, or risk question.",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="flex h-[430px] flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
      <header className="border-b border-slate-100 px-4 py-3">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-700">Agent Chat</h3>
        <p className="text-xs text-slate-500">Ingest context, explain risk reasoning, and recommend next actions.</p>
      </header>

      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {messages.map((message, idx) => (
          <article
            key={`${message.role}-${idx}`}
            className={`rounded-xl px-3 py-2 text-sm ${
              message.role === "user"
                ? "ml-8 bg-slate-900 text-white"
                : "mr-8 border border-slate-200 bg-slate-50 text-slate-800"
            }`}
          >
            <p>{message.text}</p>
            {message.reasoning && message.reasoning.length > 0 && (
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-600">
                {message.reasoning.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            )}
            {message.callToAction && message.callToAction.length > 0 && (
              <div className="mt-3 rounded-lg bg-rose-50 p-2 text-xs text-rose-900">
                <p className="mb-1 font-semibold">Call to action</p>
                <ul className="list-disc space-y-1 pl-4">
                  {message.callToAction.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
          </article>
        ))}
      </div>

      <footer className="border-t border-slate-100 p-3">
        <div className="flex gap-2">
          <input
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void onSend();
              }
            }}
            placeholder="Ask: Where should we route C-section referrals this week?"
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none ring-emerald-500 focus:ring-2"
          />
          <button
            type="button"
            onClick={() => void onSend()}
            disabled={loading}
            className="rounded-lg bg-emerald-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            {loading ? "Thinking..." : "Send"}
          </button>
        </div>
      </footer>
    </section>
  );
}
