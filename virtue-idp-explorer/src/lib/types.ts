export type ClaimType = "procedure" | "equipment" | "capability";
export type Confidence = "High" | "Medium" | "Low";
export type ReviewStatus = "Unreviewed" | "Verified" | "Disputed";

export type FacilityClaim = {
  id: string;
  type: ClaimType;
  text: string;
  confidence: Confidence;
  reviewStatus: ReviewStatus;
  citation: {
    document: string;
    snippet: string;
    anchor: string;
  };
};

export type OverlayKey = "all" | "csection" | "oxygen" | "infectious";

export type FacilityRecord = {
  id: string;
  name: string;
  city: string;
  country: string;
  lat: number;
  lng: number;
  facilityTypeId: "hospital" | "clinic" | "doctor" | "dentist" | "pharmacy";
  operatorTypeId: "public" | "private";
  specialties: string[];
  hasCSection: boolean;
  hasOxygenSupply: boolean;
  hasInfectiousDiseaseCapability: boolean;
  riskScore: number;
  riskReasoning: string[];
  callToAction: string[];
  claims: FacilityClaim[];
  verificationSummary: {
    verified: number;
    unreviewed: number;
    disputed: number;
  };
};

export type ChatRequest = {
  message: string;
  selectedOverlay: OverlayKey;
  facilities: Array<{
    id: string;
    name: string;
    city: string;
    country: string;
    lat: number;
    lng: number;
    facilityTypeId: FacilityRecord["facilityTypeId"];
    specialties: string[];
    riskScore: number;
    hasCSection: boolean;
    hasOxygenSupply: boolean;
    hasInfectiousDiseaseCapability: boolean;
    callToAction: string[];
    claims: FacilityClaim[];
  }>;
};

export type ChatResponse = {
  answer: string;
  reasoning: string[];
  callToAction: string[];
};
