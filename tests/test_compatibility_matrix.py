from pathlib import Path

from virtue_ai.models import OrganizationType, RawFacilityRecord, SuspicionFlag, VerificationStatus
from virtue_ai.pipeline import IntelligenceEngine
from virtue_ai.storage import InMemoryStore


def _write_matrix(path: Path) -> None:
    path.write_text(
        "specialty,procedure_term,compatibility_score,risk_penalty_if_mismatch,rationale\n"
        "dentistry,root canal,0.95,0,Expected dentistry to perform root canal\n"
        "orthopedic surgery,root canal,0.05,20,Not expected for orthopedic specialty\n",
        encoding="utf-8",
    )


def test_specialty_procedure_matrix_drives_mismatch_risk():
    store = InMemoryStore()
    engine = IntelligenceEngine(store)

    engine.ingest_records(
        [
            RawFacilityRecord(
                row_id="m1",
                source_url="https://ghanahospitals.org/facility-ortho",
                name="Ortho Care",
                organization_type=OrganizationType.FACILITY,
                pk_unique_id="m_1",
                phone_numbers=["+233500030001"],
                address_city="Accra",
                address_country="Ghana",
                specialties=["orthopedic surgery"],
                procedure=["Performs root canal treatment"],
                equipment=[],
                capability=[],
            ),
            RawFacilityRecord(
                row_id="m2",
                source_url="https://ghanahospitals.org/facility-dent",
                name="Dental Care",
                organization_type=OrganizationType.FACILITY,
                pk_unique_id="m_2",
                phone_numbers=["+233500030002"],
                address_city="Accra",
                address_country="Ghana",
                specialties=["dentistry"],
                procedure=["Performs root canal treatment"],
                equipment=[],
                capability=[],
            ),
        ]
    )

    matrix_path = Path("/tmp/compatibility_rules.csv")
    _write_matrix(matrix_path)
    loaded = engine.load_compatibility_matrix(str(matrix_path))
    assert loaded >= 2

    engine.run_full_pipeline()

    ortho_claim = next(
        c for c in store.claims.values() if c.facility_canonical_id == store.row_to_canonical["m1"] and "root canal" in c.claim_text.lower()
    )
    dental_claim = next(
        c for c in store.claims.values() if c.facility_canonical_id == store.row_to_canonical["m2"] and "root canal" in c.claim_text.lower()
    )

    ortho_ver = store.verifications[ortho_claim.claim_id]
    dental_ver = store.verifications[dental_claim.claim_id]

    assert SuspicionFlag.SPECIALTY_PROCEDURE_MISMATCH in ortho_ver.suspicion_flags
    assert ortho_ver.verification_status == VerificationStatus.SUSPICIOUS
    assert any("compatibility mismatch" in r.lower() for r in ortho_ver.reasoning)

    assert SuspicionFlag.SPECIALTY_PROCEDURE_MISMATCH not in dental_ver.suspicion_flags
    assert dental_ver.verification_status == VerificationStatus.VERIFIED
    assert any("compatibility check passed" in r.lower() for r in dental_ver.reasoning)

    assert ortho_ver.risk_impact_score > dental_ver.risk_impact_score
