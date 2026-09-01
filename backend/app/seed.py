"""Manually seed the MongoDB collections with the initial Forest Fire data.

Run from the backend directory after setting MONGO_URI:
    MONGO_URI='mongodb+srv://...' python -m app.seed
"""

import asyncio

from pymongo import ReplaceOne

from app.db import close_db, connect_db, get_database
from app.models.alert import Alert
from app.models.blockchain_record import BlockchainRecord
from app.models.zone import Factor, Zone


ZONES = [
    Zone(
        id="F-102", name="Chennai Forest Region X", lat=12.9716, lng=79.1588,
        risk_score=0.87, level="high", temperature=38, humidity=22, wind_speed=28,
        rainfall=0, vegetation="Dry", trend=[0.42, 0.51, 0.6, 0.58, 0.7, 0.79, 0.87],
        factors=[
            Factor(label="Vegetation Dryness", value=32),
            Factor(label="High Temperature", value=26),
            Factor(label="Wind Speed", value=18),
            Factor(label="Low Humidity", value=16),
            Factor(label="Historical Fires", value=8),
        ],
        prevention_priority="high",
        recommended=["Increase monitoring", "Inspect firebreak", "Prepare fire resources"],
    ),
    Zone(
        id="A-17", name="Nilgiri Buffer Zone A-17", lat=11.4102, lng=76.6950,
        risk_score=0.89, level="critical", temperature=41, humidity=18, wind_speed=34,
        rainfall=0, vegetation="Very Dry", trend=[0.55, 0.6, 0.66, 0.71, 0.8, 0.85, 0.89],
        factors=[
            Factor(label="Vegetation Dryness", value=30),
            Factor(label="High Temperature", value=24),
            Factor(label="Wind Speed", value=24),
            Factor(label="Low Humidity", value=14),
            Factor(label="Historical Fires", value=8),
        ],
        prevention_priority="critical",
        recommended=[
            "Deploy patrol team", "Emergency resource preparation",
            "Restrict high-risk activities", "Inspect access routes",
        ],
    ),
    Zone(
        id="B-04", name="Western Ghats Slope B-04", lat=10.8505, lng=76.2711,
        risk_score=0.34, level="moderate", temperature=29, humidity=48, wind_speed=12,
        rainfall=4, vegetation="Moderate", trend=[0.2, 0.22, 0.28, 0.3, 0.29, 0.33, 0.34],
        factors=[
            Factor(label="Vegetation Dryness", value=12),
            Factor(label="High Temperature", value=10),
            Factor(label="Wind Speed", value=6),
            Factor(label="Low Humidity", value=4),
            Factor(label="Historical Fires", value=2),
        ],
        prevention_priority="low", recommended=["Routine monitoring"],
    ),
    Zone(
        id="C-21", name="Coastal Reserve C-21", lat=13.0827, lng=80.2707,
        risk_score=0.12, level="low", temperature=31, humidity=61, wind_speed=9,
        rainfall=12, vegetation="Moist", trend=[0.1, 0.09, 0.11, 0.1, 0.12, 0.11, 0.12],
        factors=[
            Factor(label="Vegetation Dryness", value=3),
            Factor(label="High Temperature", value=4),
            Factor(label="Wind Speed", value=2),
            Factor(label="Low Humidity", value=2),
            Factor(label="Historical Fires", value=1),
        ],
        prevention_priority="low", recommended=["No action needed"],
    ),
]

ALERTS = [
    Alert(id="ALT-001", tier="emergency_alert", title="Immediate Evacuation Warning", message="Extreme risk detected. High winds coupled with very dry vegetation near Nilgiri. Deploy emergency response teams immediately.", timestamp="2026-08-24T14:30:00Z", zone_id="A-17", zone_name="Nilgiri Buffer Zone A-17"),
    Alert(id="ALT-002", tier="critical_prevention_alert", title="Pre-fire Risk Escalation", message="Risk score exceeded 0.85. Increase surveillance, establish wet firebreaks, and mobilize localized water tankers.", timestamp="2026-08-24T12:15:00Z", zone_id="F-102", zone_name="Chennai Forest Region X"),
    Alert(id="ALT-003", tier="prevention_notice", title="Routine Controlled Burn Verification", message="Dryness starting to rise. Schedule a routine review of the local buffer strips within the Western Ghats Slope.", timestamp="2026-08-24T09:00:00Z", zone_id="B-04", zone_name="Western Ghats Slope B-04"),
    Alert(id="ALT-004", tier="prevention_notice", title="Safe Zone Monitoring Confirmation", message="Conditions optimal. Normal telemetry feeds verified. Keep routine monitoring active.", timestamp="2026-08-24T08:00:00Z", zone_id="C-21", zone_name="Coastal Reserve C-21"),
]

BLOCKCHAIN_RECORDS = [
    BlockchainRecord(id="REC-901", timestamp="2026-08-24T14:45:00Z", zone_id="A-17", zone_name="Nilgiri Buffer Zone A-17", action="Emergency Patrol Dispatched", status="In Progress", tx_hash="0x7a3f5b12c8e9d0f4a2b6c7d8e9f0a1b2c3d4e5f6", risk_score=0.89),
    BlockchainRecord(id="REC-902", timestamp="2026-08-24T13:00:00Z", zone_id="F-102", zone_name="Chennai Forest Region X", action="Firebreak Inspection", status="Completed", tx_hash="0x1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u", risk_score=0.87),
    BlockchainRecord(id="REC-903", timestamp="2026-08-24T11:30:00Z", zone_id="B-04", zone_name="Western Ghats Slope B-04", action="Sensors Calibrated", status="Completed", tx_hash="0x9a8b7c6d5e4f3g2h1i0j9k8l7m6n5o4p3q2r1s0t", risk_score=0.34),
]


async def upsert_models(collection_name: str, models: list) -> None:
    operations = [
        ReplaceOne({"id": model.id}, model.model_dump(by_alias=True), upsert=True)
        for model in models
    ]
    await get_database()[collection_name].bulk_write(operations)


async def seed() -> None:
    await connect_db()
    try:
        await upsert_models("zones", ZONES)
        await upsert_models("alerts", ALERTS)
        await upsert_models("blockchain_records", BLOCKCHAIN_RECORDS)
        print("Seeded 4 zones, 4 alerts, and 3 blockchain records.")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(seed())
