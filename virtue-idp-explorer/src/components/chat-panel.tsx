"use client";

import { useState } from "react";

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
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          selectedOverlay,
          facilities: facilities.map((facility) => ({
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
