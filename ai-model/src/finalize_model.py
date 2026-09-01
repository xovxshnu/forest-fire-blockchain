import pandas as pd
import joblib
import sys
import os
from sklearn.ensemble import RandomForestClassifier

# Add ai-model/src to path
sys.path.append(os.path.join(os.getcwd(), 'ai-model/src'))
import feature_config

RANDOM_STATE = 42

def finalize():
    df = pd.read_csv('ai-model/data/processed/algerian_forest_fires_clean.csv')
    
    # Target Encoding
    # not fire = 0, fire = 1
    df['target'] = df[feature_config.TARGET_COLUMN].apply(lambda x: 1 if x == 'fire' else 0)
    
    X = df[feature_config.FEATURE_SET_B]
    y = df['target']
    
    # Final training
    model = RandomForestClassifier(random_state=RANDOM_STATE)
    model.fit(X, y)
    
    # Save artifact
    joblib.dump(model, 'ai-model/models/forest_fire_random_forest.joblib')
    print("Model saved to ai-model/models/forest_fire_random_forest.joblib")
    
    # Verify load
    loaded_model = joblib.load('ai-model/models/forest_fire_random_forest.joblib')
    sample = X.iloc[[0]]
    pred = loaded_model.predict(sample)
    print("Verification: Sample prediction successful.")

if __name__ == '__main__':
    finalize()
