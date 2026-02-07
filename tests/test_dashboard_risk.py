from virtue_ai.models import OrganizationType, RawFacilityRecord
from virtue_ai.pipeline import IntelligenceEngine
from virtue_ai.storage import InMemoryStore


def test_dashboard_risk_includes_oxygen_lifesaving_sensitive_reasoning_and_cta():
    store = InMemoryStore()
    engine = IntelligenceEngine(store)

    engine.ingest_records(
        [
            RawFacilityRecord(
                row_id="high_1",
                source_url="https://facebook.com/high-risk-facility",
                name="Critical Care Site A",
                organization_type=OrganizationType.FACILITY,
                pk_unique_id="100",
                phone_numbers=["+233501000001"],
                address_city="Accra",
                address_country="Ghana",
                capability=[
                    "Provides emergency surgery and ICU services",
                    "Offers maternity and neonatal intensive care",
                ],
                equipment=[],
                procedure=[],
                specialties=[],
            ),
            RawFacilityRecord(
                row_id="low_1",
                source_url="https://ghanahospitals.org/low-risk-facility",
                name="Verified Care Site B",
                organization_type=OrganizationType.FACILITY,
                pk_unique_id="200",
                phone_numbers=["+233501000002"],
                address_city="Kumasi",
                address_country="Ghana",
                capability=["Provides emergency care and maternity services"],
                equipment=["Has on-site oxygen plant and ICU monitors"],
                procedure=["Performs emergency laparotomy and cesarean delivery"],
                specialties=["emergencyMedicine", "gynecologyAndObstetrics"],
            ),
        ]
    )
    engine.run_full_pipeline()

    overview = engine.get_dashboard_overview(top_n_claims=3)
    assert overview.summary["facility_count"] == 2
    assert overview.facilities

    high_card = overview.facilities[0]
    assert high_card.risk_score >= overview.facilities[1].risk_score
    assert high_card.risk_reasoning
    assert high_card.call_to_action
    assert any("oxygen" in reason.lower() for reason in high_card.risk_reasoning)
    assert any("lifesaving" in reason.lower() for reason in high_card.risk_reasoning)

    assert high_card.claim_reasoning
    top_claim = high_card.claim_reasoning[0]
    assert top_claim.reasoning
    assert top_claim.citations
    assert top_claim.risk_impact_score >= 0
