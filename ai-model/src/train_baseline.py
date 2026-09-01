import pandas as pd
import numpy as np
from sklearn.model_selection import StratifiedKFold, train_test_split, cross_validate
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, roc_auc_score, confusion_matrix
import sys
import os

# Add ai-model/src to path to import feature_config
sys.path.append(os.path.join(os.getcwd(), 'ai-model/src'))
import feature_config

RANDOM_STATE = 42

def train_and_evaluate():
    df = pd.read_csv('ai-model/data/processed/algerian_forest_fires_clean.csv')
    
    # Encode Target (fire=1, not fire=0)
    df['target'] = df[feature_config.TARGET_COLUMN].apply(lambda x: 1 if x == 'fire' else 0)
    
    feature_sets = {
        'Set A': feature_config.FEATURE_SET_A,
        'Set B': feature_config.FEATURE_SET_B
    }
    
    models = {
        'Logistic Regression': Pipeline([('scaler', StandardScaler()), ('clf', LogisticRegression(random_state=RANDOM_STATE))]),
        'Random Forest': RandomForestClassifier(random_state=RANDOM_STATE),
        'Gradient Boosting': GradientBoostingClassifier(random_state=RANDOM_STATE)
    }
    
    results = []
    
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=RANDOM_STATE)
    
    for set_name, features in feature_sets.items():
        X = df[features]
        y = df['target']
        
        for model_name, model in models.items():
            cv_results = cross_validate(model, X, y, cv=skf, 
                                        scoring=['accuracy', 'precision', 'recall', 'f1', 'roc_auc'])
            
            results.append({
                'Feature Set': set_name,
                'Model': model_name,
                'Accuracy Mean': cv_results['test_accuracy'].mean(),
                'Accuracy Std': cv_results['test_accuracy'].std(),
                'Precision Mean': cv_results['test_precision'].mean(),
                'Recall Mean': cv_results['test_recall'].mean(),
                'F1 Mean': cv_results['test_f1'].mean(),
                'ROC-AUC Mean': cv_results['test_roc_auc'].mean()
            })
            
    return pd.DataFrame(results), df

if __name__ == "__main__":
    results_df, df = train_and_evaluate()
    results_df.to_csv('ai-model/models/baseline_results.csv', index=False)
    print(results_df)
    
    # Holdout Test for leading candidate
    # Leading is usually Gradient Boosting with Set B based on domain experience
    X = df[feature_config.FEATURE_SET_B]
    y = df['target']
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, stratify=y, random_state=RANDOM_STATE)
    
    clf = GradientBoostingClassifier(random_state=RANDOM_STATE)
    clf.fit(X_train, y_train)
    y_pred = clf.predict(X_test)
    
    print('\n--- Holdout Test Results (GBM + Set B) ---')
    print('Accuracy:', accuracy_score(y_test, y_pred))
    print('Precision:', precision_score(y_test, y_pred))
    print('Recall:', recall_score(y_test, y_pred))
    print('F1:', f1_score(y_test, y_pred))
    print('ROC-AUC:', roc_auc_score(y_test, y_pred))
    print('Confusion Matrix:\n', confusion_matrix(y_test, y_pred))
