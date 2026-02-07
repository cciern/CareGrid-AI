from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from virtue_ai.models import (
    AgentStepTrace,
    CanonicalFacility,
    ClaimCitation,
    ClaimReasoningItem,
    ClaimType,
    ClaimVerification,
    DashboardFacilityCard,
    DashboardOverview,
    FacilityClaim,
    FacilityReadinessProfile,
    MedicalDesertCell,
    OrganizationType,
    PlannerRecommendation,
    RawFacilityRecord,
    SuspicionFlag,
    VerificationStatus,
)
from virtue_ai.storage import InMemoryStore


METADATA_LEAKAGE_TERMS = {
    "phone",
    "email",
    "website",
    "always open",
    "currently closed",
    "located at",
    "address",
}

GENERIC_CAPABILITY_TERMS = {
    "quality care",
    "excellent service",
    "health care institution",
    "best care",
    "treats all kinds",
}

HIGH_ACUITY_TERMS = {
    "icu",
    "trauma",
    "emergency",
    "surgery",
    "dialysis",
    "maternity",
    "cesarean",
    "blood bank",
}

OXYGEN_SUPPLY_TERMS = {
    "oxygen",
    "piped oxygen",
    "oxygen plant",
    "medical gas",
    "oxygen concentrator",
}

LIFESAVING_TERMS = HIGH_ACUITY_TERMS | {
    "ventilator",
    "nicu",
    "resuscitation",
    "life support",
}

SENSITIVE_TOPIC_TERMS = {
    "maternal",
    "maternity",
    "obstetric",
    "gynecology",
    "neonatal",
    "pediatric",
    "children",
    "mental health",
    "psychiatry",
    "hiv",
    "aids",
    "oncology",
    "dialysis",
}

SOURCE_TRUST_WEIGHTS = {
    "ghanahospitals.org": 0.9,
    "hefra.gov.gh": 0.9,
    "chstgh.org": 0.85,
    "accraspecialisteye.com": 0.75,
    "ghanayello.com": 0.65,
    "ghanabusinessweb.com": 0.55,
    "facebook.com": 0.45,
    "linkedin.com": 0.4,
    "vymaps.com": 0.35,
}


@dataclass
class CompatibilityRule:
    specialty: str
    procedure_term: str
    compatibility_score: float
    risk_penalty_if_mismatch: float
    rationale: str


def _safe_list(value: Optional[str]) -> List[str]:
    if value is None:
        return []
    stripped = value.strip()
    if not stripped or stripped.lower() == "null":
        return []
    if stripped in {"[]", "['']", '[""]'}:
        return []
    for parser in (json.loads,):
        try:
            parsed = parser(stripped)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
    if stripped.startswith("[") and stripped.endswith("]"):
        inner = stripped[1:-1].strip()
        if not inner:
            return []
        parts = [p.strip().strip("'").strip('"') for p in inner.split(",")]
        return [p for p in parts if p]
    return [stripped]


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _domain(url: str) -> str:
    parsed = urlparse(url)
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


class IntelligenceEngine:
    """Databricks-first MVP logic implemented in pure Python for portability in this environment."""

    def __init__(self, store: Optional[InMemoryStore] = None) -> None:
        self.store = store or InMemoryStore()
        self.compatibility_rules: Dict[Tuple[str, str], CompatibilityRule] = {}

    def ingest_csv(self, csv_path: str) -> int:
        with open(csv_path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            records: List[RawFacilityRecord] = []
            for idx, row in enumerate(reader, start=1):
                row_id = row.get("unique_id") or f"row_{idx:06d}"
                org_type = (row.get("organization_type") or "facility").strip().lower()
                if org_type not in {"facility", "ngo"}:
                    org_type = "facility"

                records.append(
                    RawFacilityRecord(
                        row_id=row_id,
                        source_url=(row.get("source_url") or "").strip(),
                        name=(row.get("name") or "").strip(),
                        organization_type=OrganizationType(org_type),
                        pk_unique_id=(row.get("pk_unique_id") or "").strip() or None,
                        content_table_id=(row.get("content_table_id") or "").strip() or None,
                        phone_numbers=_safe_list(row.get("phone_numbers")),
                        official_website=(row.get("officialWebsite") or "").strip() or None,
                        websites=_safe_list(row.get("websites")),
                        description=(row.get("description") or "").strip() or None,
                        address_city=(row.get("address_city") or "").strip() or None,
                        address_state_or_region=(row.get("address_stateOrRegion") or "").strip() or None,
                        address_country=(row.get("address_country") or "").strip() or None,
                        specialties=_safe_list(row.get("specialties")),
                        procedure=_safe_list(row.get("procedure")),
                        equipment=_safe_list(row.get("equipment")),
                        capability=_safe_list(row.get("capability")),
                    )
                )
        self.ingest_records(records)
        return len(records)

    def ingest_records(self, records: Sequence[RawFacilityRecord]) -> int:
        for record in records:
            self.store.raw_records[record.row_id] = record
        return len(records)

    def load_compatibility_matrix(self, matrix_path: str) -> int:
        path = Path(matrix_path)
        if not path.exists():
            raise FileNotFoundError(f"Compatibility matrix file not found: {matrix_path}")

        suffix = path.suffix.lower()
        if suffix == ".json":
            rules = self._parse_compatibility_json(path)
        else:
            rules = self._parse_compatibility_csv(path)

        self.compatibility_rules = {(rule.specialty, rule.procedure_term): rule for rule in rules}
        return len(self.compatibility_rules)

    def _parse_compatibility_json(self, path: Path) -> List[CompatibilityRule]:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("rules", [])
        if not isinstance(raw, list):
            raise ValueError("JSON compatibility matrix must be a list of rule objects or {\"rules\": [...]} structure")

        rules: List[CompatibilityRule] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            specialty = _norm(str(item.get("specialty", "")))
            procedure_term = _norm(str(item.get("procedure_term", "")))
            if not specialty or not procedure_term:
                continue
            score = float(item.get("compatibility_score", 0.0))
            penalty = float(item.get("risk_penalty_if_mismatch", 15.0))
            rationale = str(item.get("rationale", "Compatibility matrix rule")).strip() or "Compatibility matrix rule"
            rules.append(
                CompatibilityRule(
                    specialty=specialty,
                    procedure_term=procedure_term,
                    compatibility_score=max(0.0, min(1.0, score)),
                    risk_penalty_if_mismatch=max(0.0, penalty),
                    rationale=rationale,
                )
            )
        return rules

    def _parse_compatibility_csv(self, path: Path) -> List[CompatibilityRule]:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError("Compatibility matrix CSV must include headers")
            headers = [h.strip() for h in reader.fieldnames]
            header_norm = {_norm(h) for h in headers}

            long_format = {"specialty", "procedure_term", "compatibility_score"}.issubset(header_norm)
            if long_format:
                return self._parse_csv_long_format(reader)
            return self._parse_csv_wide_format(path, headers)

    def _parse_csv_long_format(self, reader: csv.DictReader) -> List[CompatibilityRule]:
        rules: List[CompatibilityRule] = []
        for row in reader:
            specialty = _norm(str(row.get("specialty", "")))
            procedure_term = _norm(str(row.get("procedure_term", "")))
            if not specialty or not procedure_term:
                continue
            score = float(row.get("compatibility_score", 0.0))
            penalty = float(row.get("risk_penalty_if_mismatch", 15.0))
            rationale = str(row.get("rationale", "Compatibility matrix rule")).strip() or "Compatibility matrix rule"
            rules.append(
                CompatibilityRule(
                    specialty=specialty,
                    procedure_term=procedure_term,
                    compatibility_score=max(0.0, min(1.0, score)),
                    risk_penalty_if_mismatch=max(0.0, penalty),
                    rationale=rationale,
                )
            )
        return rules

    def _parse_csv_wide_format(self, path: Path, headers: List[str]) -> List[CompatibilityRule]:
        # Wide format supports user tables where first column is specialty and each remaining column is a procedure score.
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            first_header = headers[0]
            procedure_headers = headers[1:]
            rules: List[CompatibilityRule] = []
            for row in reader:
                specialty = _norm(str(row.get(first_header, "")))
                if not specialty:
                    continue
                for procedure in procedure_headers:
                    score_raw = str(row.get(procedure, "")).strip()
                    if not score_raw:
                        continue
                    try:
                        score = float(score_raw)
                    except ValueError:
                        continue
                    rules.append(
                        CompatibilityRule(
                            specialty=specialty,
                            procedure_term=_norm(procedure),
                            compatibility_score=max(0.0, min(1.0, score)),
                            risk_penalty_if_mismatch=15.0,
                            rationale="Wide matrix compatibility score",
                        )
                    )
        return rules

    def run_full_pipeline(self) -> Dict[str, int]:
        self.store.reset_intelligence_outputs()
        canonical_count = self.resolve_facility_identities()
        claim_count = self.extract_claims()
        verification_count = self.verify_claims()
        readiness_count = self.build_readiness_profiles()
        desert_count = self.compute_medical_deserts()
        return {
            "canonical_facilities": canonical_count,
            "claims": claim_count,
            "verifications": verification_count,
            "readiness_profiles": readiness_count,
            "desert_cells": desert_count,
        }

    def resolve_facility_identities(self) -> int:
        groups: Dict[str, List[RawFacilityRecord]] = defaultdict(list)
        for record in self.store.raw_records.values():
            if record.pk_unique_id:
                key = f"pk:{record.pk_unique_id}"
            else:
                city = _norm(record.address_city or "")
                key = f"name:{_norm(record.name)}|city:{city}|org:{record.organization_type.value}"
            groups[key].append(record)

        for _, members in groups.items():
            canonical_id = self.store.next_id("facility")
            seed = members[0]
            phones: List[str] = []
            for member in members:
                for phone in member.phone_numbers:
                    normalized = phone.replace(" ", "").replace("-", "")
                    if normalized not in phones:
                        phones.append(normalized)
            facility = CanonicalFacility(
                canonical_id=canonical_id,
                name=seed.name,
                organization_type=seed.organization_type,
                city=seed.address_city,
                state_or_region=seed.address_state_or_region,
                country=seed.address_country,
                phone_numbers=phones,
                source_rows=[m.row_id for m in members],
            )
            self.store.canonical_facilities[canonical_id] = facility
            for member in members:
                self.store.row_to_canonical[member.row_id] = canonical_id

        return len(self.store.canonical_facilities)

    def extract_claims(self) -> int:
        for record in self.store.raw_records.values():
            canonical_id = self.store.row_to_canonical.get(record.row_id)
            if not canonical_id:
                continue

            self._extract_claim_set(canonical_id, record, record.procedure, ClaimType.PROCEDURE, 0.82)
            self._extract_claim_set(canonical_id, record, record.equipment, ClaimType.EQUIPMENT, 0.8)
            self._extract_claim_set(canonical_id, record, record.capability, ClaimType.CAPABILITY, 0.76)
            self._extract_claim_set(canonical_id, record, record.specialties, ClaimType.SPECIALTY, 0.88)

            if record.description:
                lowered = _norm(record.description)
                if any(term in lowered for term in {"bed", "ward", "theatre", "oxygen"}):
                    claim_id = self.store.next_id("claim")
                    self.store.claims[claim_id] = FacilityClaim(
                        claim_id=claim_id,
                        facility_canonical_id=canonical_id,
                        claim_type=ClaimType.INFRASTRUCTURE,
                        claim_text=record.description,
                        normalized_term=lowered[:120],
                        evidence_snippet=record.description[:220],
                        source_url=record.source_url,
                        source_row_id=record.row_id,
                        extract_confidence=0.7,
                    )

        return len(self.store.claims)

    def _extract_claim_set(
        self,
        canonical_id: str,
        record: RawFacilityRecord,
        values: Iterable[str],
        claim_type: ClaimType,
        base_confidence: float,
    ) -> None:
        for entry in values:
            text = re.sub(r"\s+", " ", entry).strip()
            if not text:
                continue
            claim_id = self.store.next_id("claim")
            normalized = _norm(text)
            self.store.claims[claim_id] = FacilityClaim(
                claim_id=claim_id,
                facility_canonical_id=canonical_id,
                claim_type=claim_type,
                claim_text=text,
                normalized_term=normalized[:120],
                evidence_snippet=text[:220],
                source_url=record.source_url,
                source_row_id=record.row_id,
                extract_confidence=base_confidence,
            )

    def verify_claims(self) -> int:
        facility_claims: Dict[str, List[FacilityClaim]] = defaultdict(list)
        for claim in self.store.claims.values():
            facility_claims[claim.facility_canonical_id].append(claim)

        now = datetime.now(tz=timezone.utc)
        for claim in self.store.claims.values():
            flags: List[SuspicionFlag] = []
            contradictions: List[str] = []
            reasoning: List[str] = []
            risk_tags: List[str] = []

            text = _norm(claim.claim_text)
            score = claim.extract_confidence
            reasoning.append(f"Base extraction confidence={claim.extract_confidence:.2f}")
            score *= SOURCE_TRUST_WEIGHTS.get(_domain(claim.source_url), 0.5)
            reasoning.append(
                f"Source trust weight={SOURCE_TRUST_WEIGHTS.get(_domain(claim.source_url), 0.5):.2f} "
                f"from domain={_domain(claim.source_url)}"
            )

            if any(term in text for term in OXYGEN_SUPPLY_TERMS):
                risk_tags.append("oxygen_supply")
            if any(term in text for term in LIFESAVING_TERMS):
                risk_tags.append("lifesaving")
            if any(term in text for term in SENSITIVE_TOPIC_TERMS):
                risk_tags.append("sensitive_topic")

            if claim.claim_type == ClaimType.CAPABILITY and any(term in text for term in METADATA_LEAKAGE_TERMS):
                flags.append(SuspicionFlag.METADATA_LEAKAGE)
                reasoning.append("Capability claim contains non-clinical metadata tokens (phone/email/address/open-hours)")

            if claim.claim_type == ClaimType.CAPABILITY and any(term in text for term in GENERIC_CAPABILITY_TERMS):
                flags.append(SuspicionFlag.VAGUE_CLAIM)
                reasoning.append("Capability claim is generic and lacks specific clinical detail")

            if any(term in text for term in HIGH_ACUITY_TERMS):
                if not self._has_high_acuity_support(claim.facility_canonical_id):
                    flags.append(SuspicionFlag.OVERCLAIM)
                    reasoning.append("High-acuity claim lacks corroborating procedure/equipment/specialty evidence")

            contradictions = self._detect_contradictions(claim, facility_claims[claim.facility_canonical_id])
            if contradictions:
                flags.append(SuspicionFlag.CONTRADICTION)
                reasoning.append(f"Contradiction detected against {len(contradictions)} peer claim(s)")

            compatibility_penalty = 0.0
            compatibility_assessment = self._assess_specialty_procedure_compatibility(
                claim=claim,
                facility_claims=facility_claims[claim.facility_canonical_id],
            )
            if compatibility_assessment is not None:
                mismatch_detected, penalty, compatibility_reason = compatibility_assessment
                reasoning.append(compatibility_reason)
                if mismatch_detected:
                    flags.append(SuspicionFlag.SPECIALTY_PROCEDURE_MISMATCH)
                    compatibility_penalty = penalty
                    risk_tags.append("specialty_procedure_mismatch")

            if SuspicionFlag.CONTRADICTION in flags:
                status = VerificationStatus.CONFLICTING
                score = min(score, 0.35)
                reasoning.append("Marked conflicting due to contradiction rule")
            elif flags:
                status = VerificationStatus.SUSPICIOUS
                score = min(score, 0.45)
                reasoning.append("Marked suspicious due to one or more risk flags")
            elif score >= 0.7:
                status = VerificationStatus.VERIFIED
                reasoning.append("Marked verified because confidence threshold >= 0.70 with no risk flags")
            elif score >= 0.45:
                status = VerificationStatus.WEAK_EVIDENCE
                reasoning.append("Marked weak_evidence because confidence is between 0.45 and 0.70")
            else:
                status = VerificationStatus.UNVERIFIABLE
                reasoning.append("Marked unverifiable because confidence < 0.45")

            risk_impact = self._calculate_claim_risk_impact(status, flags, risk_tags, compatibility_penalty)
            reasoning.append(f"Risk impact score={risk_impact:.1f}")

            self.store.verifications[claim.claim_id] = ClaimVerification(
                claim_id=claim.claim_id,
                verification_status=status,
                verification_confidence=round(score, 4),
                suspicion_flags=flags,
                contradicting_claim_ids=contradictions,
                reasoning=reasoning,
                risk_tags=sorted(set(risk_tags)),
                risk_impact_score=round(risk_impact, 2),
                verified_at=now,
            )

        return len(self.store.verifications)

    def _calculate_claim_risk_impact(
        self,
        status: VerificationStatus,
        flags: List[SuspicionFlag],
        risk_tags: List[str],
        compatibility_penalty: float = 0.0,
    ) -> float:
        impact = 0.0
        if status == VerificationStatus.CONFLICTING:
            impact += 24.0
        elif status == VerificationStatus.SUSPICIOUS:
            impact += 16.0
        elif status == VerificationStatus.UNVERIFIABLE:
            impact += 12.0
        elif status == VerificationStatus.WEAK_EVIDENCE:
            impact += 6.0

        if "oxygen_supply" in risk_tags and status in {
            VerificationStatus.SUSPICIOUS,
            VerificationStatus.CONFLICTING,
            VerificationStatus.UNVERIFIABLE,
            VerificationStatus.WEAK_EVIDENCE,
        }:
            impact += 18.0
        if "lifesaving" in risk_tags and status in {
            VerificationStatus.SUSPICIOUS,
            VerificationStatus.CONFLICTING,
            VerificationStatus.UNVERIFIABLE,
            VerificationStatus.WEAK_EVIDENCE,
        }:
            impact += 14.0
        if "sensitive_topic" in risk_tags and status in {
            VerificationStatus.SUSPICIOUS,
            VerificationStatus.CONFLICTING,
            VerificationStatus.UNVERIFIABLE,
            VerificationStatus.WEAK_EVIDENCE,
        }:
            impact += 10.0
        if SuspicionFlag.CONTRADICTION in flags:
            impact += 10.0
        if SuspicionFlag.OVERCLAIM in flags:
            impact += 8.0
        if SuspicionFlag.SPECIALTY_PROCEDURE_MISMATCH in flags:
            impact += 6.0
        impact += compatibility_penalty

        return max(0.0, min(50.0, impact))

    def _assess_specialty_procedure_compatibility(
        self,
        claim: FacilityClaim,
        facility_claims: Sequence[FacilityClaim],
    ) -> Optional[Tuple[bool, float, str]]:
        if claim.claim_type != ClaimType.PROCEDURE:
            return None
        if not self.compatibility_rules:
            return None

        claim_text = _norm(claim.claim_text)
        specialties = [
            _norm(c.claim_text)
            for c in facility_claims
            if c.claim_type == ClaimType.SPECIALTY
        ]
        if not specialties:
            return None

        best_rule: Optional[CompatibilityRule] = None
        for specialty in specialties:
            for (rule_specialty, rule_procedure), rule in self.compatibility_rules.items():
                if rule_specialty not in specialty:
                    continue
                if rule_procedure in claim_text:
                    if best_rule is None or rule.compatibility_score > best_rule.compatibility_score:
                        best_rule = rule

        if best_rule is None:
            return (
                False,
                0.0,
                "Compatibility matrix loaded but no matching specialty/procedure rule found for this claim.",
            )

        if best_rule.compatibility_score < 0.4:
            reason = (
                f"Compatibility mismatch: specialty/procedure score={best_rule.compatibility_score:.2f} "
                f"(threshold=0.40). Rationale: {best_rule.rationale}"
            )
            return True, best_rule.risk_penalty_if_mismatch, reason

        reason = (
            f"Compatibility check passed with score={best_rule.compatibility_score:.2f}. "
            f"Rationale: {best_rule.rationale}"
        )
        return False, 0.0, reason

    def _has_high_acuity_support(self, facility_id: str) -> bool:
        support_types = {ClaimType.PROCEDURE, ClaimType.EQUIPMENT, ClaimType.SPECIALTY, ClaimType.INFRASTRUCTURE}
        for claim in self.store.list_facility_claims(facility_id):
            if claim.claim_type in support_types and any(term in _norm(claim.claim_text) for term in HIGH_ACUITY_TERMS):
                return True
        return False

    def _detect_contradictions(self, claim: FacilityClaim, peers: Sequence[FacilityClaim]) -> List[str]:
        text = _norm(claim.claim_text)
        contradiction_markers = []
        if "currently closed" in text:
            contradiction_markers.append("always open")
        if "always open" in text or "24-hour" in text or "24 hours" in text:
            contradiction_markers.append("currently closed")

        if not contradiction_markers:
            return []

        contradictions: List[str] = []
        for peer in peers:
            if peer.claim_id == claim.claim_id:
                continue
            peer_text = _norm(peer.claim_text)
            if any(marker in peer_text for marker in contradiction_markers):
                contradictions.append(peer.claim_id)
        return contradictions

    def build_readiness_profiles(self) -> int:
        now = datetime.now(tz=timezone.utc)
        for facility_id, facility in self.store.canonical_facilities.items():
            claims = self.store.list_facility_claims(facility_id)

            verified_specialties = [
                c.claim_text
                for c in claims
                if c.claim_type == ClaimType.SPECIALTY
                and self.store.verifications.get(c.claim_id)
                and self.store.verifications[c.claim_id].verification_status == VerificationStatus.VERIFIED
            ]
            verified_capabilities = [
                c.claim_text
                for c in claims
                if c.claim_type in {ClaimType.CAPABILITY, ClaimType.PROCEDURE, ClaimType.EQUIPMENT, ClaimType.INFRASTRUCTURE}
                and self.store.verifications.get(c.claim_id)
                and self.store.verifications[c.claim_id].verification_status == VerificationStatus.VERIFIED
            ]

            if claims:
                high_acuity_verified = sum(
                    1
                    for c in claims
                    if self.store.verifications.get(c.claim_id)
                    and self.store.verifications[c.claim_id].verification_status == VerificationStatus.VERIFIED
                    and any(term in _norm(c.claim_text) for term in HIGH_ACUITY_TERMS)
                )
                critical_score = high_acuity_verified / max(1, len(claims))
            else:
                critical_score = 0.0

            completeness_inputs = [facility.name, facility.city, facility.country]
            if facility.phone_numbers:
                completeness_inputs.append(facility.phone_numbers[0])
            completeness_score = sum(1 for v in completeness_inputs if v) / 4.0

            risk_score, risk_level, risk_reasoning, call_to_action = self._compute_facility_risk(
                facility_id=facility_id,
                claims=claims,
                data_completeness_score=completeness_score,
            )

            top_claim_reasoning = self._top_claim_reasoning_map(claims, top_n=5)

            self.store.readiness_profiles[facility_id] = FacilityReadinessProfile(
                facility_canonical_id=facility_id,
                specialties_verified=sorted(set(verified_specialties)),
                capabilities_verified=sorted(set(verified_capabilities)),
                critical_capability_score=round(critical_score, 4),
                data_completeness_score=round(completeness_score, 4),
                risk_score=round(risk_score, 2),
                risk_level=risk_level,
                risk_reasoning=risk_reasoning,
                call_to_action=call_to_action,
                claim_reasoning=top_claim_reasoning,
                last_verified_at=now,
            )
        return len(self.store.readiness_profiles)

    def _compute_facility_risk(
        self,
        facility_id: str,
        claims: Sequence[FacilityClaim],
        data_completeness_score: float,
    ) -> Tuple[float, str, List[str], List[str]]:
        if not claims:
            return 75.0, "high", ["No claims available for verification"], [
                "Ingest additional source records before using this facility in routing decisions.",
                "Trigger manual verification outreach to establish baseline capabilities.",
            ]

        verifications = [self.store.verifications[c.claim_id] for c in claims if c.claim_id in self.store.verifications]
        uncertain = [
            v
            for v in verifications
            if v.verification_status in {
                VerificationStatus.SUSPICIOUS,
                VerificationStatus.CONFLICTING,
                VerificationStatus.UNVERIFIABLE,
                VerificationStatus.WEAK_EVIDENCE,
            }
        ]
        base_uncertain_ratio = len(uncertain) / max(1, len(verifications))
        risk_score = base_uncertain_ratio * 35.0
        risk_reasoning = [f"Uncertain claim ratio={base_uncertain_ratio:.2f} contributed {base_uncertain_ratio * 35.0:.1f} risk points."]

        completeness_penalty = (1.0 - data_completeness_score) * 20.0
        risk_score += completeness_penalty
        risk_reasoning.append(
            f"Data completeness score={data_completeness_score:.2f} contributed {completeness_penalty:.1f} risk points."
        )

        oxygen_claims = [c for c in claims if any(term in _norm(c.claim_text) for term in OXYGEN_SUPPLY_TERMS)]
        oxygen_uncertain = [
            c
            for c in oxygen_claims
            if c.claim_id in self.store.verifications
            and self.store.verifications[c.claim_id].verification_status in {
                VerificationStatus.SUSPICIOUS,
                VerificationStatus.CONFLICTING,
                VerificationStatus.UNVERIFIABLE,
                VerificationStatus.WEAK_EVIDENCE,
            }
        ]
        if not oxygen_claims:
            risk_score += 14.0
            risk_reasoning.append("No oxygen-supply evidence found; added 14.0 risk points.")
        elif oxygen_uncertain:
            oxygen_penalty = min(24.0, 8.0 + (6.0 * len(oxygen_uncertain)))
            risk_score += oxygen_penalty
            risk_reasoning.append(
                f"Oxygen-supply claims uncertain ({len(oxygen_uncertain)}); added {oxygen_penalty:.1f} risk points."
            )
        else:
            risk_reasoning.append("Oxygen-supply capability has verified support.")

        lifesaving_claims = [c for c in claims if any(term in _norm(c.claim_text) for term in LIFESAVING_TERMS)]
        lifesaving_uncertain = [
            c
            for c in lifesaving_claims
            if c.claim_id in self.store.verifications
            and self.store.verifications[c.claim_id].verification_status in {
                VerificationStatus.SUSPICIOUS,
                VerificationStatus.CONFLICTING,
                VerificationStatus.UNVERIFIABLE,
                VerificationStatus.WEAK_EVIDENCE,
            }
        ]
        if lifesaving_uncertain:
            lifesaving_penalty = min(20.0, 6.0 + (4.0 * len(lifesaving_uncertain)))
            risk_score += lifesaving_penalty
            risk_reasoning.append(
                f"Lifesaving capability claims uncertain ({len(lifesaving_uncertain)}); added {lifesaving_penalty:.1f} risk points."
            )

        sensitive_claims = [c for c in claims if any(term in _norm(c.claim_text) for term in SENSITIVE_TOPIC_TERMS)]
        sensitive_uncertain = [
            c
            for c in sensitive_claims
            if c.claim_id in self.store.verifications
            and self.store.verifications[c.claim_id].verification_status in {
                VerificationStatus.SUSPICIOUS,
                VerificationStatus.CONFLICTING,
                VerificationStatus.UNVERIFIABLE,
                VerificationStatus.WEAK_EVIDENCE,
            }
        ]
        if sensitive_uncertain:
            sensitive_penalty = min(16.0, 4.0 + (3.0 * len(sensitive_uncertain)))
            risk_score += sensitive_penalty
            risk_reasoning.append(
                f"Sensitive-topic claims uncertain ({len(sensitive_uncertain)}); added {sensitive_penalty:.1f} risk points."
            )

        mismatch_claims = [
            v
            for v in uncertain
            if SuspicionFlag.SPECIALTY_PROCEDURE_MISMATCH in v.suspicion_flags
        ]
        if mismatch_claims:
            mismatch_penalty = min(18.0, 4.0 + (4.0 * len(mismatch_claims)))
            risk_score += mismatch_penalty
            risk_reasoning.append(
                f"Specialty/procedure mismatches detected ({len(mismatch_claims)}); added {mismatch_penalty:.1f} risk points."
            )

        risk_score = max(0.0, min(100.0, risk_score))
        if risk_score >= 70.0:
            risk_level = "high"
        elif risk_score >= 40.0:
            risk_level = "medium"
        else:
            risk_level = "low"

        call_to_action: List[str] = []
        if not oxygen_claims or oxygen_uncertain:
            call_to_action.append("Run targeted oxygen supply verification call this month.")
        if lifesaving_uncertain:
            call_to_action.append("Escalate lifesaving capability claims to priority clinical review.")
        if sensitive_uncertain:
            call_to_action.append("Assign senior reviewer for sensitive-topic evidence validation.")
        if mismatch_claims:
            call_to_action.append("Review specialty-to-procedure compatibility mismatches and correct claim mapping.")
        if any(v.verification_status == VerificationStatus.CONFLICTING for v in uncertain):
            call_to_action.append("Trigger manual audit for conflicting claims before referral routing.")
        if not call_to_action:
            call_to_action.append("Maintain monthly verification cadence and monitor for new suspicious claims.")

        return risk_score, risk_level, risk_reasoning, call_to_action

    def _top_claim_reasoning_map(self, claims: Sequence[FacilityClaim], top_n: int = 5) -> Dict[str, List[str]]:
        ranked_claims = sorted(
            claims,
            key=lambda c: self.store.verifications.get(c.claim_id).risk_impact_score
            if self.store.verifications.get(c.claim_id)
            else 0.0,
            reverse=True,
        )
        output: Dict[str, List[str]] = {}
        for claim in ranked_claims[:top_n]:
            verification = self.store.verifications.get(claim.claim_id)
            if not verification:
                continue
            lines = [
                f"Claim: {claim.claim_text}",
                f"Status: {verification.verification_status.value}",
                f"Confidence: {verification.verification_confidence:.2f}",
                f"Risk impact: {verification.risk_impact_score:.1f}",
            ]
            lines.extend(verification.reasoning[:4])
            output[claim.claim_id] = lines
        return output

    def compute_medical_deserts(self) -> int:
        self.store.desert_cells.clear()
        specialty_targets = [
            "emergencyMedicine",
            "generalSurgery",
            "gynecologyAndObstetrics",
            "pediatrics",
            "internalMedicine",
        ]

        facilities_by_region: Dict[str, List[str]] = defaultdict(list)
        for facility_id, facility in self.store.canonical_facilities.items():
            region = facility.state_or_region or facility.city or facility.country or "unknown"
            facilities_by_region[region].append(facility_id)

        for region, facility_ids in facilities_by_region.items():
            for specialty in specialty_targets:
                supporting = []
                for facility_id in facility_ids:
                    profile = self.store.readiness_profiles.get(facility_id)
                    if not profile:
                        continue
                    if any(_norm(specialty) in _norm(s) for s in profile.specialties_verified):
                        supporting.append(facility_id)

                supply = len(supporting)
                demand_proxy = max(1.0, len(facility_ids) / 2.0)
                severity = demand_proxy / max(1.0, supply)
                cell_id = self.store.next_id("desert")
                self.store.desert_cells[cell_id] = MedicalDesertCell(
                    geo_cell_id=f"{region}:{specialty}",
                    specialty=specialty,
                    demand_proxy_score=round(demand_proxy, 4),
                    supply_confidence_score=round(float(supply), 4),
                    desert_severity=round(severity, 4),
                    nearest_verified_facilities=supporting[:5],
                )

        return len(self.store.desert_cells)

    def get_dashboard_overview(self, top_n_claims: int = 3) -> DashboardOverview:
        generated_at = datetime.now(tz=timezone.utc)
        cards: List[DashboardFacilityCard] = []
        for facility_id, facility in self.store.canonical_facilities.items():
            profile = self.store.readiness_profiles.get(facility_id)
            if not profile:
                continue
            cards.append(self._build_dashboard_facility_card(facility_id, top_n_claims=top_n_claims))

        cards.sort(key=lambda c: c.risk_score, reverse=True)
        summary = {
            "facility_count": len(cards),
            "high_risk": sum(1 for c in cards if c.risk_level == "high"),
            "medium_risk": sum(1 for c in cards if c.risk_level == "medium"),
            "low_risk": sum(1 for c in cards if c.risk_level == "low"),
        }
        return DashboardOverview(generated_at=generated_at, summary=summary, facilities=cards)

    def get_dashboard_facility(self, facility_id: str, top_n_claims: int = 5) -> DashboardFacilityCard:
        if facility_id not in self.store.canonical_facilities:
            raise ValueError(f"Facility {facility_id} not found")
        profile = self.store.readiness_profiles.get(facility_id)
        if not profile:
            raise ValueError(f"No readiness profile for facility {facility_id}")
        return self._build_dashboard_facility_card(facility_id, top_n_claims=top_n_claims)

    def _build_dashboard_facility_card(self, facility_id: str, top_n_claims: int) -> DashboardFacilityCard:
        facility = self.store.canonical_facilities[facility_id]
        profile = self.store.readiness_profiles[facility_id]
        claims = self.store.list_facility_claims(facility_id)
        claims_sorted = sorted(
            claims,
            key=lambda c: self.store.verifications.get(c.claim_id).risk_impact_score
            if self.store.verifications.get(c.claim_id)
            else 0.0,
            reverse=True,
        )

        claim_items: List[ClaimReasoningItem] = []
        for claim in claims_sorted[:top_n_claims]:
            verification = self.store.verifications.get(claim.claim_id)
            if not verification:
                continue
            claim_items.append(
                ClaimReasoningItem(
                    claim_id=claim.claim_id,
                    claim_text=claim.claim_text,
                    verification_status=verification.verification_status,
                    verification_confidence=verification.verification_confidence,
                    risk_impact_score=verification.risk_impact_score,
                    risk_tags=verification.risk_tags,
                    reasoning=verification.reasoning,
                    citations=[
                        ClaimCitation(
                            source_row_id=claim.source_row_id,
                            source_url=claim.source_url,
                            evidence_snippet=claim.evidence_snippet,
                        )
                    ],
                )
            )

        readiness_score = (profile.critical_capability_score * 0.7) + (profile.data_completeness_score * 0.3)
        return DashboardFacilityCard(
            facility_id=facility_id,
            facility_name=facility.name,
            location=self._facility_location(facility),
            risk_score=profile.risk_score,
            risk_level=profile.risk_level,
            risk_reasoning=profile.risk_reasoning,
            call_to_action=profile.call_to_action,
            readiness_score=round(readiness_score, 3),
            claim_reasoning=claim_items,
        )

    def _facility_location(self, facility: CanonicalFacility) -> str:
        parts = [p for p in [facility.city, facility.state_or_region, facility.country] if p]
        return ", ".join(parts) if parts else "unknown"

    def planner_query(self, question: str, top_k: int = 5) -> Tuple[PlannerRecommendation, List[AgentStepTrace]]:
        trace_id = self.store.next_id("trace")
        traces: List[AgentStepTrace] = []

        query = _norm(question)
        specialty_hint = self._infer_specialty(query)
        location_hint = self._infer_location(query)

        traces.append(
            AgentStepTrace(
                step_id="parse_intent",
                trace_id=trace_id,
                name="parse_intent",
                input_refs=[question],
                output_summary=f"specialty_hint={specialty_hint}, location_hint={location_hint}",
                created_at=datetime.now(tz=timezone.utc),
            )
        )

        candidate_facilities = self._retrieve_candidates(specialty_hint, location_hint)
        traces.append(
            AgentStepTrace(
                step_id="retrieve_candidates",
                trace_id=trace_id,
                name="retrieve_candidates",
                input_refs=[specialty_hint or "none", location_hint or "none"],
                output_summary=f"candidate_count={len(candidate_facilities)}",
                created_at=datetime.now(tz=timezone.utc),
            )
        )

        ranked = self._rank_candidates(candidate_facilities)
        top_ranked = ranked[:top_k]
        traces.append(
            AgentStepTrace(
                step_id="rank_actions",
                trace_id=trace_id,
                name="rank_actions",
                input_refs=[facility_id for facility_id, _ in top_ranked],
                output_summary=f"top_ranked={len(top_ranked)}",
                created_at=datetime.now(tz=timezone.utc),
            )
        )

        actions: List[str] = []
        citations: List[ClaimCitation] = []

        if not top_ranked:
            actions.append("No high-confidence match found. Prioritize manual verification callouts and local partner outreach.")
            priority = "high"
            impact = "Unblocks routing decisions by resolving critical data uncertainty."
        else:
            for facility_id, score in top_ranked:
                facility = self.store.canonical_facilities[facility_id]
                actions.append(
                    f"Route case triage to {facility.name} ({facility.city or facility.state_or_region or 'location unknown'}) with readiness score {score:.2f}."
                )
                citations.extend(self._collect_citations(facility_id, max_items=2))
            priority = "medium"
            impact = "Reduces referral search and handoff time with verified capability routing."

        recommendation = PlannerRecommendation(
            recommendation_id=self.store.next_id("recommendation"),
            question=question,
            actions=actions,
            priority=priority,
            estimated_impact=impact,
            citations=citations[:10],
            agent_trace_id=trace_id,
        )
        self.store.recommendations[recommendation.recommendation_id] = recommendation
        self.store.traces[trace_id] = traces
        return recommendation, traces

    def _infer_specialty(self, query: str) -> Optional[str]:
        hint_map = {
            "emergency": "emergencyMedicine",
            "surgery": "generalSurgery",
            "maternity": "gynecologyAndObstetrics",
            "obstetric": "gynecologyAndObstetrics",
            "child": "pediatrics",
            "pediatric": "pediatrics",
            "internal": "internalMedicine",
            "trauma": "emergencyMedicine",
        }
        for token, specialty in hint_map.items():
            if token in query:
                return specialty
        return None

    def _infer_location(self, query: str) -> Optional[str]:
        for facility in self.store.canonical_facilities.values():
            for candidate in [facility.city, facility.state_or_region, facility.country]:
                if candidate and _norm(candidate) in query:
                    return candidate
        return None

    def _retrieve_candidates(self, specialty_hint: Optional[str], location_hint: Optional[str]) -> List[str]:
        candidates = []
        for facility_id, facility in self.store.canonical_facilities.items():
            profile = self.store.readiness_profiles.get(facility_id)
            if not profile:
                continue
            if location_hint:
                location_values = [facility.city or "", facility.state_or_region or "", facility.country or ""]
                if not any(_norm(location_hint) == _norm(v) for v in location_values if v):
                    continue
            if specialty_hint:
                if not any(_norm(specialty_hint) in _norm(value) for value in profile.specialties_verified):
                    continue
            candidates.append(facility_id)
        return candidates

    def _rank_candidates(self, facility_ids: Sequence[str]) -> List[Tuple[str, float]]:
        ranked: List[Tuple[str, float]] = []
        for facility_id in facility_ids:
            profile = self.store.readiness_profiles.get(facility_id)
            if not profile:
                continue
            readiness_score = (profile.critical_capability_score * 0.7) + (profile.data_completeness_score * 0.3)
            risk_penalty = profile.risk_score / 100.0
            score = max(0.0, readiness_score - (risk_penalty * 0.35))
            ranked.append((facility_id, score))
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked

    def _collect_citations(self, facility_id: str, max_items: int = 3) -> List[ClaimCitation]:
        citations: List[ClaimCitation] = []
        for claim in self.store.list_facility_claims(facility_id):
            verification = self.store.verifications.get(claim.claim_id)
            if not verification or verification.verification_status not in {
                VerificationStatus.VERIFIED,
                VerificationStatus.WEAK_EVIDENCE,
            }:
                continue
            citations.append(
                ClaimCitation(
                    source_row_id=claim.source_row_id,
                    source_url=claim.source_url,
                    evidence_snippet=claim.evidence_snippet,
                )
            )
            if len(citations) >= max_items:
                break
        return citations
