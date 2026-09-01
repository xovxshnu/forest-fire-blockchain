import pandas as pd
from app.ml.model_loader import get_model, get_contract, get_policy

def predict_fire(input_data: dict) -> dict:
    model = get_model()
    contract = get_contract()
    policy = get_policy()
    
    # Ensure feature order matches model
    feature_order = list(contract.keys())
    input_df = pd.DataFrame([input_data])[feature_order]
    
    # Predict
    proba = model.predict_proba(input_df)[0][1] # Probability of 'fire'
    predicted_class = 'fire' if proba >= 0.5 else 'not fire'
    
    # Risk policy mapping
    risk_level = "UNKNOWN"
    if proba < 0.20:
        risk_level = "LOW"
    elif proba < 0.50:
        risk_level = "MEDIUM"
    elif proba < 0.75:
        risk_level = "HIGH"
    else:
        risk_level = "CRITICAL"
        
    return {
        "fire_probability": round(float(proba), 2),
        "predicted_class": predicted_class,
        "risk_level": risk_level
    }
