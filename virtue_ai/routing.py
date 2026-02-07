from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from virtue_ai.models import ClaimType, VerificationStatus
from virtue_ai.storage import InMemoryStore


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


def estimate_travel_minutes(distance_km: float, average_kmh: float = 45.0) -> int:
    if average_kmh <= 0:
        average_kmh = 45.0
    hours = distance_km / average_kmh
    return max(1, int(round(hours * 60)))


@dataclass
class FacilityGeoPoint:
    facility_id: str
    name: str
    lat: float
    lng: float


class ReferralPlanner:
    def __init__(self, store: InMemoryStore) -> None:
        self.store = store

    def build_plan(
        self,
        need: str,
        origin_lat: float,
        origin_lng: float,
        top_k: int = 5,
    ) -> Dict[str, object]:
        need_norm = need.strip().lower()

        candidates = self._candidate_facilities_for_need(need_norm)
        enriched = []
        for facility in candidates:
            distance = haversine_km(origin_lat, origin_lng, facility.lat, facility.lng)
            enriched.append(
                {
                    "facility_id": facility.facility_id,
                    "name": facility.name,
                    "distance_km": round(distance, 2),
                    "travel_minutes_est": estimate_travel_minutes(distance),
                }
            )
        enriched.sort(key=lambda x: x["distance_km"])
        top = enriched[:top_k]

        step1 = top[0] if len(top) > 0 else None
        step2 = top[1] if len(top) > 1 else step1
        step3 = top[2] if len(top) > 2 else step2

        return {
            "need": need,
            "origin": {"lat": origin_lat, "lng": origin_lng},
            "options": top,
            "plan": {
                "step_1_stabilization_center": step1,
                "step_2_definitive_care_center": step2,
                "step_3_follow_up_clinic": step3,
            },
            "note": "Travel time is estimated via haversine distance and average road speed. Integrate routing API for production-grade ETA.",
        }

    def _candidate_facilities_for_need(self, need_norm: str) -> List[FacilityGeoPoint]:
        result: List[FacilityGeoPoint] = []

        # In this MVP backend, map geometry may be provided in future; default deterministic fallback from stored country/city is omitted.
        # We still support candidate ranking by need and include placeholder coordinates when unavailable.

        for facility_id, facility in self.store.canonical_facilities.items():
            if not self._facility_matches_need(facility_id, need_norm):
                continue

            # Placeholder coordinate generation from deterministic hash for now.
            lat, lng = self._pseudo_coordinates(facility.name, facility.city or facility.country or "Ghana")
            result.append(FacilityGeoPoint(facility_id=facility_id, name=facility.name, lat=lat, lng=lng))

        return result

    def _facility_matches_need(self, facility_id: str, need_norm: str) -> bool:
        claims = self.store.list_facility_claims(facility_id)
        if not claims:
            return False

        for claim in claims:
            verification = self.store.verifications.get(claim.claim_id)
            if not verification:
                continue
            if verification.verification_status not in {
                VerificationStatus.VERIFIED,
                VerificationStatus.WEAK_EVIDENCE,
            }:
                continue
            text = claim.claim_text.lower()
            if need_norm in text:
                return True

        for claim in claims:
            if claim.claim_type == ClaimType.SPECIALTY and need_norm in claim.claim_text.lower():
                return True

        # Basic aliasing for key planner needs
        aliases = {
            "c-section": ["c-section", "cesarean", "obstetric", "maternity"],
            "trauma": ["trauma", "emergency", "icu"],
            "dialysis": ["dialysis", "renal", "nephrology"],
            "infectious": ["infectious", "hiv", "aids", "art"],
        }
        for key, terms in aliases.items():
            if key in need_norm:
                return any(any(term in claim.claim_text.lower() for term in terms) for claim in claims)

        return False

    def _pseudo_coordinates(self, name: str, location: str) -> tuple[float, float]:
        seed = f"{name}:{location}"
        value = 0
        for ch in seed:
            value = (value * 33 + ord(ch)) % 1000003
        lat = 4.8 + (value % 700) / 100.0  # Ghana-ish latitude span for demo
        lng = -3.5 + ((value // 700) % 700) / 100.0
        return round(lat, 6), round(lng, 6)
