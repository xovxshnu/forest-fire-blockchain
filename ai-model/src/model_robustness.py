import pandas as pd
import numpy as np
from sklearn.model_selection import StratifiedKFold, RepeatedStratifiedKFold, cross_validate
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, roc_auc_score, confusion_matrix
from sklearn.inspection import permutation_importance
import sys
import os

sys.path.append(os.path.join(os.getcwd(), 'ai-model/src'))
import feature_config

RANDOM_STATE = 42

def perform_experiments():
    df = pd.read_csv('ai-model/data/processed/algerian_forest_fires_clean.csv')
    df['target'] = df[feature_config.TARGET_COLUMN].apply(lambda x: 1 if x == 'fire' else 0)
    
    # 1. Region Holdout
    bejaia = df[df['region'] == 'Bejaia']
    sba = df[df['region'] == 'Sidi-Bel Abbes']
    
    region_experiments = [
        ('Bejaia_to_SBA', bejaia, sba),
        ('SBA_to_Bejaia', sba, bejaia)
    ]
    
    models = {
        'Random Forest': RandomForestClassifier(random_state=RANDOM_STATE),
        'Gradient Boosting': GradientBoostingClassifier(random_state=RANDOM_STATE)
    }
    
    region_results = []
    for exp_name, train_data, test_data in region_experiments:
        for model_name, model in models.items():
            for set_name, features in [('Set B', feature_config.FEATURE_SET_B)]:
                model.fit(train_data[features], train_data['target'])
                preds = model.predict(test_data[features])
                region_results.append({
                    'experiment': exp_name,
                    'model': model_name,
                    'f1': f1_score(test_data['target'], preds),
                    'recall': recall_score(test_data['target'], preds)
                })
    
    # 2. Repeated Stratified CV
    rskf = RepeatedStratifiedKFold(n_splits=5, n_repeats=10, random_state=RANDOM_STATE)
    cv_results = []
    
    for model_name, model in models.items():
        scores = cross_validate(model, df[feature_config.FEATURE_SET_B], df['target'], 
                                cv=rskf, scoring=['f1', 'recall', 'roc_auc'])
        cv_results.append({
            'model': model_name,
            'f1_mean': scores['test_f1'].mean(),
            'f1_std': scores['test_f1'].std(),
            'recall_mean': scores['test_recall'].mean(),
            'roc_auc_mean': scores['test_roc_auc'].mean()
        })
        
        # Permutation Importance
        model.fit(df[feature_config.FEATURE_SET_B], df['target'])
        perm_importance = permutation_importance(model, df[feature_config.FEATURE_SET_B], df['target'], random_state=RANDOM_STATE)
        print(f'Importance ({model_name}):', dict(zip(feature_config.FEATURE_SET_B, perm_importance.importances_mean)))

    return pd.DataFrame(region_results), pd.DataFrame(cv_results)

if __name__ == '__main__':
    region_df, cv_df = perform_experiments()
    region_df.to_csv('ai-model/models/robustness_results.csv', index=False)
    print('\n--- Region Holdout Results ---')
    print(region_df)
    print('\n--- Repeated CV Results ---')
    print(cv_df)
