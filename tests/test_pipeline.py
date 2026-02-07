from virtue_ai.models import OrganizationType, RawFacilityRecord
from virtue_ai.pipeline import IntelligenceEngine
from virtue_ai.storage import InMemoryStore


def _seed_records():
    return [
        RawFacilityRecord(
            row_id="r1",
            source_url="https://facebook.com/facility-a",
            name="Facility A",
            organization_type=OrganizationType.FACILITY,
            pk_unique_id="1",
            phone_numbers=["+233500000001"],
            address_city="Accra",
            address_state_or_region="Greater Accra",
            address_country="Ghana",
            capability=["Provides emergency surgery and ICU services"],
            procedure=[],
            equipment=[],
            specialties=[],
        ),
        RawFacilityRecord(
            row_id="r2",
            source_url="https://ghanahospitals.org/facility-b",
            name="Facility B",
            organization_type=OrganizationType.FACILITY,
            pk_unique_id="2",
            phone_numbers=["+233500000002"],
            address_city="Kumasi",
            address_state_or_region="Ashanti",
            address_country="Ghana",
            specialties=["emergencyMedicine"],
            procedure=["Performs emergency laparotomy"],
            equipment=["Has oxygen plant and ICU monitors"],
            capability=["24-hour emergency care"],
        ),
    ]


def test_full_pipeline_builds_readiness_and_deserts():
    store = InMemoryStore()
    engine = IntelligenceEngine(store)
    engine.ingest_records(_seed_records())

    result = engine.run_full_pipeline()

    assert result["canonical_facilities"] == 2
    assert result["claims"] >= 5
    assert result["verifications"] == result["claims"]
    assert result["readiness_profiles"] == 2
    assert result["desert_cells"] > 0


def test_planner_query_returns_trace_and_citations():
    store = InMemoryStore()
    engine = IntelligenceEngine(store)
    engine.ingest_records(_seed_records())
    engine.run_full_pipeline()

    recommendation, traces = engine.planner_query("Find emergency care options in Kumasi", top_k=3)

    assert recommendation.actions
    assert recommendation.agent_trace_id
    assert len(traces) == 3
    assert traces[0].step_id == "parse_intent"
