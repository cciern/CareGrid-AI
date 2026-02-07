import { NextResponse } from "next/server";

type VoiceRequest = {
  text: string;
};

function normalizeVoiceId(raw: string | undefined): string {
  const fallback = "EXAVITQu4vr4xnSDxMaL";
  const value = raw?.trim();
  if (!value) return fallback;
  // ElevenLabs voice IDs are URL-path safe tokens; guard against malformed values.
  return /^[A-Za-z0-9_-]+$/.test(value) ? value : fallback;
}

export async function POST(request: Request) {
  const payload = (await request.json()) as VoiceRequest;
  const text = payload.text?.trim();

  if (!text) {
    return NextResponse.json({ error: "Text is required" }, { status: 400 });
  }

  const apiKey = process.env.ELEVENLABS_API_KEY?.trim();
  if (!apiKey) {
    return NextResponse.json(
      { error: "ELEVENLABS_API_KEY is not configured." },
      { status: 500 },
    );
  }

  const voiceId = normalizeVoiceId(process.env.ELEVENLABS_VOICE_ID);
  const modelId = (process.env.ELEVENLABS_MODEL_ID || "eleven_multilingual_v2").trim();
  const endpoint = `https://api.elevenlabs.io/v1/text-to-speech/${encodeURIComponent(voiceId)}`;

  let elevenResponse: Response;
  try {
    elevenResponse = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "xi-api-key": apiKey,
      },
      body: JSON.stringify({
        text,
        model_id: modelId,
        voice_settings: {
          stability: 0.45,
          similarity_boost: 0.65,
          style: 0.3,
          use_speaker_boost: true,
        },
      }),
    });
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Unknown fetch failure";
    return NextResponse.json(
      {
        error:
          "Failed to reach ElevenLabs. Check ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID format, and deployment network access.",
        detail,
      },
      { status: 502 },
    );
  }

  if (!elevenResponse.ok) {
    const errorBody = await elevenResponse.text();
    return NextResponse.json(
      { error: `ElevenLabs request failed: ${errorBody}` },
      { status: 502 },
    );
  }

  const audio = await elevenResponse.arrayBuffer();
  return new Response(audio, {
    status: 200,
    headers: {
      "Content-Type": "audio/mpeg",
      "Cache-Control": "no-store",
    },
  });
}
