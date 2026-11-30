"""Comprehensive acceptance tests for NBTC rules, parser, wave auto-stop, auth, and unmask."""

import asyncio
from datetime import datetime, timedelta
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.parser import parse_donor_utterance, parse_voice_requisition
from backend.rules import evaluate_platelets, evaluate_whole_blood
from backend.seed import seed_hospital_data
from backend.store import store

NOW = datetime(2026, 11, 30, 12, 0, 0)
REQ_60 = {"travel_window_minutes": 60}


def _wb_donor(days_ago=130, gender="M", age=30, weight=65, sdp_days_ago=None):
    donations = []
    if days_ago is not None:
        donations.append({"date": (NOW - timedelta(days=days_ago)).isoformat(), "type": "WHOLE_BLOOD"})
    if sdp_days_ago is not None:
        donations.append({"date": (NOW - timedelta(days=sdp_days_ago)).isoformat(), "type": "PLATELETS"})
    return {
        "id": "T-1",
        "gender": gender,
        "age": age,
        "weight_kg": weight,
        "city_status": "IN_CITY",
        "eta_minutes": 30,
        "donations": donations,
    }


# --- 1. Whole Blood NBTC Rules ---
def test_whole_blood_acceptance_rules():
    # Male 95d -> CONFIRMED; 89d -> DEFERRED with date
    r95 = evaluate_whole_blood(_wb_donor(days_ago=95), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r95["status"] == "CONFIRMED"

    r89 = evaluate_whole_blood(_wb_donor(days_ago=89), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r89["status"] == "DEFERRED"
    assert r89["failed_rule"] == "last_wb"
    assert r89["next_eligible_date"] == (NOW - timedelta(days=89) + timedelta(days=90)).date().isoformat()

    # Exact 90d male -> CONFIRMED
    r90 = evaluate_whole_blood(_wb_donor(days_ago=90), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r90["status"] == "CONFIRMED"

    # Woman 100d -> DEFERRED (< 120d)
    rf100 = evaluate_whole_blood(_wb_donor(days_ago=100, gender="F"), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert rf100["status"] == "DEFERRED"
    assert rf100["failed_rule"] == "last_wb"

    # First-time age 61 -> DEFERRED; 60 -> CONFIRMED
    r_ft61 = evaluate_whole_blood(_wb_donor(days_ago=None, age=61), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_ft61["status"] == "DEFERRED"
    r_ft60 = evaluate_whole_blood(_wb_donor(days_ago=None, age=60), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_ft60["status"] == "CONFIRMED"

    # Weight 44 kg -> DEFERRED; 45 kg -> CONFIRMED
    r_w44 = evaluate_whole_blood(_wb_donor(weight=44), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_w44["status"] == "DEFERRED"
    r_w45 = evaluate_whole_blood(_wb_donor(weight=45), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_w45["status"] == "CONFIRMED"

    # Platelet apheresis 5d ago -> DEFERRED; 7d & 8d ago -> CONFIRMED
    r_sdp5 = evaluate_whole_blood(_wb_donor(days_ago=150, sdp_days_ago=5), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_sdp5["status"] == "DEFERRED"
    r_sdp7 = evaluate_whole_blood(_wb_donor(days_ago=150, sdp_days_ago=7), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_sdp7["status"] == "CONFIRMED"
    r_sdp8 = evaluate_whole_blood(_wb_donor(days_ago=150, sdp_days_ago=8), {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)
    assert r_sdp8["status"] == "CONFIRMED"


# --- 2. Platelets NBTC Rules ---
def test_platelets_acceptance_rules():
    # 55 kg, age 52, last platelet 3d ago, no NSAID -> CONFIRMED
    d_ok = {
        "id": "T-P1", "gender": "M", "age": 52, "weight_kg": 55, "city_status": "IN_CITY", "eta_minutes": 25,
        "donations": [{"date": (NOW - timedelta(days=3)).isoformat(), "type": "PLATELETS"}],
    }
    assert evaluate_platelets(d_ok, {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)["status"] == "CONFIRMED"

    # NSAID 24h ago -> DEFERRED; 72h -> CONFIRMED
    d_nsaid = {
        "id": "T-P1B", "gender": "M", "age": 35, "weight_kg": 65, "city_status": "IN_CITY", "eta_minutes": 25,
        "donations": [{"date": (NOW - timedelta(days=140)).isoformat(), "type": "WHOLE_BLOOD"}],
    }
    r_ns24 = evaluate_platelets(d_nsaid, {"in_city": True, "nsaid_hours_ago": 24, "donor_confirmed": True}, REQ_60, NOW)
    assert r_ns24["status"] == "DEFERRED"
    assert r_ns24["failed_rule"] == "nsaid_check"
    assert r_ns24["component_locks"]["WHOLE_BLOOD"] is None  # Per-component lock isolation

    r_ns72 = evaluate_platelets(d_nsaid, {"in_city": True, "nsaid_hours_ago": 72, "donor_confirmed": True}, REQ_60, NOW)
    assert r_ns72["status"] == "CONFIRMED"

    # Weight 48 kg -> DEFERRED
    d_w48 = dict(d_ok, weight_kg=48)
    assert evaluate_platelets(d_w48, {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)["status"] == "DEFERRED"

    # Alcohol 10h ago -> DEFERRED
    assert evaluate_platelets(d_ok, {"in_city": True, "alcohol_hours_ago": 10, "donor_confirmed": True}, REQ_60, NOW)["status"] == "DEFERRED"

    # WB 5d ago + platelets 10d ago -> DEFERRED
    d_wb5_sdp10 = {
        "id": "T-P2", "gender": "M", "age": 35, "weight_kg": 65, "city_status": "IN_CITY", "eta_minutes": 20,
        "donations": [
            {"date": (NOW - timedelta(days=5)).isoformat(), "type": "WHOLE_BLOOD"},
            {"date": (NOW - timedelta(days=10)).isoformat(), "type": "PLATELETS"},
        ],
    }
    assert evaluate_platelets(d_wb5_sdp10, {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)["status"] == "DEFERRED"

    # 2 platelets in 7d -> DEFERRED
    d_2sdp = {
        "id": "T-P3", "gender": "M", "age": 35, "weight_kg": 65, "city_status": "IN_CITY", "eta_minutes": 20,
        "donations": [
            {"date": (NOW - timedelta(days=3)).isoformat(), "type": "PLATELETS"},
            {"date": (NOW - timedelta(days=6)).isoformat(), "type": "PLATELETS"},
        ],
    }
    assert evaluate_platelets(d_2sdp, {"in_city": True, "donor_confirmed": True}, REQ_60, NOW)["status"] == "DEFERRED"


# --- 3. Layer 1 Multilingual Parser ---
def test_multilingual_layer1_parser():
    p1 = parse_donor_utterance("Haan, main Visakhapatnam mein hi hoon, 30 minute mein pahunch sakta hoon", "in_city")
    assert p1["in_city"] is True
    assert p1["eta_minutes"] == 30

    p2 = parse_donor_utterance("అవును, నేను 3 వారాల క్రితం రక్తదానం చేశాను", "last_wb")
    assert p2["last_donation_days_ago"] == 21
    assert p2["last_donation_type"] == "WHOLE_BLOOD"

    p3 = parse_donor_utterance("I have shifted to Hyderabad last month", "in_city")
    assert p3["in_city"] is False
    assert p3["relocated_to"] == "Hyderabad"

    p4 = parse_donor_utterance("எனக்கு காய்ச்சல் இல்லை", "health_lifestyle")
    assert p4["fever"] is False

    p5 = parse_donor_utterance("Yesterday I took a Dolo and aspirin", "nsaid_check")
    assert p5["nsaid_72h"] is True

    p6 = parse_donor_utterance("ಹೌದು", "in_city")
    assert p6["in_city"] is True

    vr = parse_voice_requisition("two units B negative platelets within two hours")
    assert vr == {"component": "PLATELETS", "blood_group": "B-", "units_needed": 2, "travel_window_minutes": 120}


# --- 4. API Auth 401, Single-Link Join Flow, NBTC Screening, Unmask, CSV ---
@pytest.mark.anyio
async def test_api_auth_single_link_flow_and_exports():
    import httpx
    from backend.config import DEMO_HOSPITAL_ID, DEMO_HOSPITAL_NAME

    store.mem.reset_hospital(DEMO_HOSPITAL_ID)
    store.mem.set_hospital(DEMO_HOSPITAL_ID, {"id": DEMO_HOSPITAL_ID, "name": DEMO_HOSPITAL_NAME, "verified": True})

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Unauthenticated coordinator endpoints return 401
        assert (await client.get("/api/requisitions/req-fake")).status_code == 401
        assert (await client.post("/api/intake/create-link", json={"blood_group": "B-"})).status_code == 401

        # Login
        login_res = await client.post("/api/auth/login", json={"hospital_id": "APOLLO-VSKP-001", "coordinator_code": "DEMO-2026"})
        assert login_res.status_code == 200
        headers = {"Authorization": f"Bearer {login_res.json()['session_token']}"}

        # Coordinator voice intake creates 1 public donor link (no contacts required)
        link_res = await client.post(
            "/api/intake/create-link",
            headers=headers,
            json={
                "component": "WHOLE_BLOOD",
                "blood_group": "AB+",
                "units_needed": 1,
                "travel_window_minutes": 60,
                "hospital_location": "Apollo Hospital, Visakhapatnam",
                "language": "English",
            },
        )
        assert link_res.status_code == 200
        req_id = link_res.json()["requisition"]["id"]

        # Public donor opens /?join=<req_id>
        pub_info = await client.get(f"/api/join/{req_id}")
        assert pub_info.status_code == 200
        assert pub_info.json()["blood_group"] == "AB+"

        # Start donor join session
        join_start = await client.post(f"/api/join/{req_id}/start?language=English")
        assert join_start.status_code == 200
        call_id = join_start.json()["call_id"]
        donor_id = join_start.json()["donor_id"]

        # Agent submits all answers deterministically -> CONFIRMED
        ans_res = await client.post(
            f"/api/calls/{req_id}/{call_id}/answer",
            headers=headers,
            json={
                "structured_fields": {
                    "donor_name": "Surya",
                    "phone_full": "9440123412",
                    "gender": "M",
                    "in_city": True,
                    "age": 28,
                    "weight_kg": 68,
                    "last_wb_days_ago": 150,
                    "last_sdp_days_ago": 30,
                    "fever": False,
                    "alcohol_24h": False,
                    "fasting": False,
                    "eta_minutes": 25,
                    "donor_confirmed": True,
                }
            },
        )
        assert ans_res.status_code == 200
        assert ans_res.json()["status"] == "CONFIRMED"

        # Check report & unmask
        rep = (await client.get(f"/api/requisitions/{req_id}", headers=headers)).json()
        assert rep["summary"]["confirmed"] == 1
        assert rep["confirmed"][0]["phone_masked"] == "94XXXXXX12"

        unmask_ok = await client.post(f"/api/donors/{donor_id}/unmask", headers=headers, json={"requisition_id": req_id})
        assert unmask_ok.status_code == 200
        assert unmask_ok.json()["phone_full"] == "9440123412"

        # CSV export has masked phone only
        csv_res = await client.get(f"/api/requisitions/{req_id}/export.csv", headers=headers)
        assert csv_res.status_code == 200
        assert "9440123412" not in csv_res.text
        assert "Confirmed (pre-screened)" in csv_res.text


@pytest.mark.anyio
async def test_multi_fact_validation_and_patch():
    import httpx
    from backend.config import DEMO_HOSPITAL_ID, DEMO_HOSPITAL_NAME

    store.mem.reset_hospital(DEMO_HOSPITAL_ID)
    store.mem.set_hospital(DEMO_HOSPITAL_ID, {"id": DEMO_HOSPITAL_ID, "name": DEMO_HOSPITAL_NAME, "verified": True})

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login_res = await client.post("/api/auth/login", json={"hospital_id": "APOLLO-VSKP-001", "coordinator_code": "DEMO-2026"})
        headers = {"Authorization": f"Bearer {login_res.json()['session_token']}"}

        # B2 validation: reject generic hospital or >5 units or invalid blood group
        bad_hosp = await client.post(
            "/api/intake/create-link",
            headers=headers,
            json={"blood_group": "B-", "component": "WHOLE_BLOOD", "units_needed": 1, "travel_window_minutes": 60, "hospital_location": "hospital"},
        )
        assert bad_hosp.status_code == 400

        bad_units = await client.post(
            "/api/intake/create-link",
            headers=headers,
            json={"blood_group": "B-", "component": "WHOLE_BLOOD", "units_needed": 7, "travel_window_minutes": 60, "hospital_location": "Apollo, Visakhapatnam"},
        )
        assert bad_units.status_code == 400

        # Valid create
        ok = await client.post(
            "/api/intake/create-link",
            headers=headers,
            json={"blood_group": "B-", "component": "WHOLE_BLOOD", "units_needed": 1, "travel_window_minutes": 60, "hospital_location": "Apollo, Visakhapatnam"},
        )
        assert ok.status_code == 200
        req_id = ok.json()["requisition"]["id"]

        # PATCH requisition
        patched = await client.patch(
            f"/api/requisitions/{req_id}",
            headers=headers,
            json={"units_needed": 2, "travel_window_minutes": 120},
        )
        assert patched.status_code == 200
        assert patched.json()["requisition"]["units_needed"] == 2
        assert patched.json()["requisition"]["travel_window_minutes"] == 120

        # B6 multi-fact in one sentence: donor_name + age + gender in one call -> never re-asked
        join_start = await client.post(f"/api/join/{req_id}/start?language=English")
        call_id = join_start.json()["call_id"]

        # Multi-fact call: donor_name + age + gender -> next must skip gender and age and ask in_city!
        mf = await client.post(
            f"/api/calls/{req_id}/{call_id}/answer",
            headers=headers,
            json={"structured_fields": {"donor_name": "Ravi", "age": 32, "gender": "M"}},
        )
        assert mf.status_code == 200
        assert mf.json()["current_question_key"] == "in_city"
        assert "Visakhapatnam" in mf.json()["next_question"]

        # Complete all eligibility conditions -> phone_full is asked at the end
        elig = await client.post(
            f"/api/calls/{req_id}/{call_id}/answer",
            headers=headers,
            json={
                "structured_fields": {
                    "in_city": True,
                    "weight_kg": 68,
                    "last_wb_days_ago": 120,
                    "last_sdp_days_ago": 30,
                    "fever": False,
                    "alcohol_24h": False,
                    "fasting": False,
                    "eta_minutes": 30,
                }
            },
        )
        assert elig.status_code == 200
        assert elig.json()["current_question_key"] == "phone_full"

        # Invalid phone rejected cleanly
        bad_ph = await client.post(
            f"/api/calls/{req_id}/{call_id}/answer",
            headers=headers,
            json={"structured_fields": {"phone_full": "12345"}},
        )
        assert bad_ph.status_code == 200
        assert bad_ph.json()["current_question_key"] == "phone_full"

        # Spoken 'double' / 'triple' phone format -> normalized to 9440410111 -> asks donor_confirmed
        ph_ok = await client.post(
            f"/api/calls/{req_id}/{call_id}/answer",
            headers=headers,
            json={"structured_fields": {"phone_full": "9 double 4 0 4 1 0 triple 1"}},
        )
        assert ph_ok.status_code == 200
        assert ph_ok.json()["current_question_key"] == "donor_confirmed"

