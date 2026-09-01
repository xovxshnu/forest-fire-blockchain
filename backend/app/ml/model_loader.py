import joblib
import json
from pathlib import Path
from typing import Any, Dict

# Define paths relative to the project root
PROJECT_ROOT = Path(__file__).resolve().parents[3]
MODEL_PATH = PROJECT_ROOT / "ai-model/models/forest_fire_random_forest.joblib"
CONTRACT_PATH = PROJECT_ROOT / "ai-model/models/model_contract.json"
POLICY_PATH = PROJECT_ROOT / "ai-model/models/risk_policy.json"

_model = None
_contract = None
_policy = None

def load_resources():
    global _model, _contract, _policy
    
    if not MODEL_PATH.exists():
        raise RuntimeError(f"Model artifact not found at {MODEL_PATH}")
    if not CONTRACT_PATH.exists():
        raise RuntimeError(f"Model contract not found at {CONTRACT_PATH}")
    if not POLICY_PATH.exists():
        raise RuntimeError(f"Risk policy not found at {POLICY_PATH}")
        
    _model = joblib.load(MODEL_PATH)
    with open(CONTRACT_PATH, 'r') as f:
        _contract = json.load(f)
    with open(POLICY_PATH, 'r') as f:
        _policy = json.load(f)
        
    # Validation: Verify feature count
    expected_features = list(_contract.keys())
    if len(expected_features) != _model.n_features_in_:
        raise RuntimeError(f"Model expects {_model.n_features_in_} features, but contract defines {len(expected_features)}")

def get_model():
    if _model is None:
        load_resources()
    return _model

def get_contract():
    if _contract is None:
        load_resources()
    return _contract

def get_policy():
    if _policy is None:
        load_resources()
    return _policy
