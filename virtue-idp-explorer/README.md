# Virtue IDP Explorer

High-trust planner UI for Virtue Foundation's Agentic Healthcare Intelligence Layer.

## What this app includes

- Interactive **Ghana map** with risk-colored facility pins.
- Overlay filters for:
  - `C-section readiness`
  - `Oxygen supply`
  - `Infectious disease capability`
- **Risk score bar graph** with color tiers.
- Evidence-first facility panel with:
  - claim confidence
  - review status
  - citation drawer
  - inline verify/dispute actions
- **Agent chat** that ingests current dashboard context and returns reasoning + call-to-action.
- CSV ingest panel for rapid hackathon data drops.
- Optional **ElevenLabs voice briefing** endpoint and UI action.

## Local setup

```bash
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Environment variables

Create `.env.local`:

```bash
ELEVENLABS_API_KEY=your_key_here
ELEVENLABS_VOICE_ID=EXAVITQu4vr4xnSDxMaL
ELEVENLABS_MODEL_ID=eleven_multilingual_v2
```

If `ELEVENLABS_API_KEY` is missing, voice generation shows an error in the UI but the rest of the dashboard works.

## API routes

- `POST /api/chat`
  - Input: planner message + facilities context
  - Output: answer + reasoning + call-to-action
- `POST /api/voice`
  - Input: `{ text: string }`
  - Output: `audio/mpeg` stream from ElevenLabs

## CSV ingest notes

Upload from left panel. Supported columns (best effort parser):

- `name`, `city` / `address_city`, `country` / `address_country`
- `lat`, `lng` (or fallback coordinates generated)
- `procedure`, `equipment`, `capability` (pipe-delimited entries)
- `specialties`
- `risk_score` (optional; otherwise computed)
- Optional booleans:
  - `has_csection`
  - `has_oxygen_supply`
  - `has_infectious_disease_capability`

## Deploy to Vercel

```bash
vercel
```

Then set env vars in Vercel project settings:

- `ELEVENLABS_API_KEY`
- `ELEVENLABS_VOICE_ID`
- `ELEVENLABS_MODEL_ID`

Redeploy after setting envs:

```bash
vercel --prod
```
