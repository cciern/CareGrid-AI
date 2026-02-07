import type { FacilityRecord, OverlayKey } from "@/lib/types";

export function riskColor(score: number): string {
  if (score >= 70) return "#c53030";
  if (score >= 40) return "#d97706";
  return "#2f855a";
}

export function riskLabel(score: number): "High" | "Medium" | "Low" {
  if (score >= 70) return "High";
  if (score >= 40) return "Medium";
  return "Low";
}

export function matchesOverlay(facility: FacilityRecord, overlay: OverlayKey): boolean {
  if (overlay === "all") return true;
  if (overlay === "csection") return facility.hasCSection;
  if (overlay === "oxygen") return facility.hasOxygenSupply;
  if (overlay === "infectious") return facility.hasInfectiousDiseaseCapability;
  return true;
}

export function computeRiskFromClaims(params: {
  hasCSection: boolean;
  hasOxygenSupply: boolean;
  hasInfectiousDiseaseCapability: boolean;
  disputedClaims: number;
  unreviewedClaims: number;
}): number {
  let score = 20;
  score += params.disputedClaims * 14;
  score += params.unreviewedClaims * 4;
  if (!params.hasOxygenSupply) score += 22;
  if (params.hasCSection && !params.hasOxygenSupply) score += 10;
  if (!params.hasInfectiousDiseaseCapability) score += 8;
  return Math.min(100, Math.max(0, score));
}
