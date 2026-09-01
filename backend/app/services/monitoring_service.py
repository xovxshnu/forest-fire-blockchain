from datetime import datetime
import asyncio
from app.db import get_database
from app.services.zone_service import ZoneService
from app.ml.predict import predict_fire
from app.routes.prediction import log_to_blockchain_and_ethereum

class MonitoringStatusHolder:
    is_running = False
    interval_seconds = 60

async def monitoring_loop(interval_seconds: int = 60, once: bool = False):
    print(f"Monitoring service started with interval {interval_seconds}s")
    MonitoringStatusHolder.is_running = True
    MonitoringStatusHolder.interval_seconds = interval_seconds
    try:
        while True:
            try:
                db = get_database()
                zones_cursor = db.zones.find({"monitoringEnabled": True}, {"_id": False})
                zones = await zones_cursor.to_list(length=None)
                
                for zone in zones:
                    try:
                        # Prepare prediction input
                        input_data = {
                            "day": 15, "month": 7,
                            "temperature": zone.get("temperature", 30.0),
                            "humidity": zone.get("humidity", 50.0),
                            "wind_speed": zone.get("windSpeed", 10.0),
                            "rain": zone.get("rainfall", 0.0),
                            "ffmc": zone.get("ffmc", 90.0),
                            "dmc": zone.get("dmc", 100.0),
                            "dc": zone.get("dc", 600.0),
                            "isi": zone.get("isi", 10.0),
                            "bui": zone.get("bui", 100.0)
                        }
                        
                        result = predict_fire(input_data)
                        new_level = result["risk_level"].upper()
                        old_level = zone.get("level", "LOW").upper()
                        
                        # Update zone status
                        scanned_at = datetime.utcnow()
                        await db.zones.update_one(
                            {"id": zone["id"]},
                            {"$set": {
                                "riskScore": result["fire_probability"],
                                "level": new_level.lower(),
                                "lastScannedAt": scanned_at
                            }}
                        )
                        
                        # Log to history
                        await db.monitoring_history.insert_one({
                            "zone_id": zone["id"],
                            "risk_score": result["fire_probability"],
                            "level": new_level.lower(),
                            "scanned_at": scanned_at
                        })
                        
                        # Blockchain logging for High/Critical if level increased or newly High/Critical
                        if new_level in ["HIGH", "CRITICAL"]:
                            # Only trigger if previous level was not High/Critical, 
                            # or if escalated from High to Critical
                            if old_level not in ["HIGH", "CRITICAL"] or (old_level == "HIGH" and new_level == "CRITICAL"):
                                await log_to_blockchain_and_ethereum(result, zone["id"])
                        
                    except Exception as e:
                        print(f"Error processing zone {zone.get('id')}: {e}")
                        continue # Continue to next zone
                        
            except Exception as e:
                print(f"Error in monitoring loop: {e}")
            
            if once:
                break
            await asyncio.sleep(interval_seconds)
    except asyncio.CancelledError:
        print("Monitoring service cancelled.")
        raise
    finally:
        MonitoringStatusHolder.is_running = False
