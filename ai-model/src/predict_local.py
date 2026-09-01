import joblib
import json
import pandas as pd
import sys
import os

# Add ai-model/src to path for feature_config
sys.path.append(os.path.join(os.getcwd(), 'ai-model/src'))
import feature_config

def predict_local(input_data):
    # Load model
    model = joblib.load('ai-model/models/forest_fire_random_forest.joblib')
    
    # Validation
    required_fields = feature_config.FEATURE_SET_B
    for field in required_fields:
        if field not in input_data:
            raise ValueError(f"Missing required field: {field}")
            
    # Arrange features in correct order
    df = pd.DataFrame([input_data])[required_fields]
    
    # Predict
    proba = model.predict_proba(df)[0][1] # Probability of 'fire' (class 1)
    predicted_class = 'fire' if proba >= 0.5 else 'not fire'
    
    # Risk policy mapping
    with open('ai-model/models/risk_policy.json', 'r') as f:
        policy = json.load(f)
        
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

if __name__ == '__main__':
    sample_input = {
      "day": 15, "month": 7, "temperature": 32.0, "humidity": 45.0,
      "wind_speed": 18.0, "rain": 0.0, "ffmc": 85.0, "dmc": 26.0,
      "dc": 120.0, "isi": 8.0, "bui": 30.0
    }
    result = predict_local(sample_input)
    print(json.dumps(result, indent=2))
