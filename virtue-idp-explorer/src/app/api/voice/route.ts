import { NextResponse } from "next/server";

type VoiceRequest = {
  text: string;
};

export async function POST(request: Request) {
  const payload = (await request.json()) as VoiceRequest;
  const text = payload.text?.trim();

  if (!text) {
    return NextResponse.json({ error: "Text is required" }, { status: 400 });
  }

  const apiKey = process.env.ELEVENLABS_API_KEY;
  if (!apiKey) {
    return NextResponse.json(
      { error: "ELEVENLABS_API_KEY is not configured." },
      { status: 500 },
    );
  }

  const voiceId = process.env.ELEVENLABS_VOICE_ID || "EXAVITQu4vr4xnSDxMaL";
  const modelId = process.env.ELEVENLABS_MODEL_ID || "eleven_multilingual_v2";

  const elevenResponse = await fetch(
    `https://api.elevenlabs.io/v1/text-to-speech/${voiceId}`,
    {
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
    },
  );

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
