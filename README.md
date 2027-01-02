# Forest Fire Watch

A forest fire early warning system. It rates fire risk from weather and fire-weather indices, suggests prevention actions, raises alerts, and records high-risk predictions in a SHA-256 hash-linked ledger, with optional Ethereum Sepolia logging.

Built with React and Vite, FastAPI, MongoDB, scikit-learn and PyTorch.

**Live demo:** https://xovxshnu.github.io/forest-fire-blockchain/

The demo is static and runs on sample data:

| In the demo | How it works |
| --- | --- |
| Risk prediction | The trained random forest, ported to JavaScript |
| Prevention plans, alerts, ledger | Computed in the browser; the ledger uses real SHA-256, and you can tamper with a block to see verification fail |
| Emergency pipeline (spread, geofence, SMS, road risk, photo CNN) | Responses recorded from the real backend for one sample report. SMS is a dry run: nothing is sent |
| NASA FIRMS, Ethereum, dispatch | Not available |

Anything you enter stays in your browser. Map tiles and fonts still load from their public providers.

## Screens

| Screen | What it does |
| --- | --- |
| Command Center | Map, status strip, monitored forests, recent alerts, ledger status |
| Risk Prediction | Enter conditions and get a fire probability and risk level |
| Live Risk Map | Forest zones with satellite, street and terrain basemaps and overlays |
| Prevention Center | Recommended actions per forest zone |
| Alerts | Alerts sorted by severity |
| Blockchain Records | Ledger blocks and chain verification |
| Monitoring Control | Automatic monitoring status |
| Citizen Reports | Review reports sent from the public `/report-fire` page |
| Emergency Intelligence | Confirmation, spread, geofence, SMS, dispatch, road risk and ledger for one incident or report |

Risk levels by fire probability: LOW below 0.20, MEDIUM below 0.50, HIGH below 0.75, otherwise CRITICAL. HIGH and CRITICAL predictions are written to the ledger and raise an alert.

## Run it

You need Python 3.12, Node.js 20.19+ or 22.12+, and MongoDB.

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows PowerShell: venv\Scripts\Activate.ps1
pip install -r requirements.txt
export MONGO_URI=mongodb://localhost:27017   # PowerShell: $env:MONGO_URI='mongodb://localhost:27017'
python -m app.seed               # sample zones, alerts and records
python -m app.seed_real_forests  # forest locations
uvicorn main:app --port 8000
```

Settings can also go in `backend/.env`. The optional features are off or dry-run until configured:

| Variable | Effect |
| --- | --- |
| `AI_IMAGE_VERIFICATION_MODEL=fire_cnn_v1` | Turns on photo verification |
| `AI_BILSTM_MODEL=fire_bilstm_v1` | Turns on next-day temporal risk |
| `FIRMS_API_KEY` | Live NASA FIRMS fire detections |
| `SMS_ENABLED`, `SMS_DRY_RUN` | SMS alerts; dry run by default |
| `ETHEREUM_DRY_RUN` | Ethereum logging; dry run by default |
| `ENABLE_MONITORING=1` | Automatic zone monitoring |

### Frontend

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173, talks to http://localhost:8000
npm test
```

A production build needs `VITE_API_URL` set to the backend's address.

### Static demo build

```bash
cd frontend
VITE_DEMO=1 npm run build    # PowerShell: $env:VITE_DEMO='1'; npm run build
```

The output in `frontend/dist` is published as is, under `/forest-fire-blockchain/`. After retraining the random forest, run `python frontend/scripts/export_demo_model.py` from the repository root and then `npm test`, which compares the JavaScript model with scikit-learn.

## Models and reported results

Figures come from the reports in `ai-model/models`.

### Random forest (risk prediction)

Trained on 244 records from the Algerian Forest Fires dataset with 11 inputs (day, month, temperature, humidity, wind speed, rain, FFMC, DMC, DC, ISI, BUI).

| Evaluation | Accuracy | Precision | Recall | F1 | ROC-AUC |
| --- | --- | --- | --- | --- | --- |
| Stratified 5-fold cross-validation (`baseline_results.csv`) | 0.975 | 0.986 | 0.971 | 0.978 | 0.998 |

- Repeated validation: mean F1 0.981, standard deviation 0.015 (`model_selection_report.txt`).
- Train on one region, test on the other (`robustness_results.csv`): F1 0.994 (Bejaia to Sidi-Bel Abbes) and 0.975 (reverse).
- The shipped model was then trained on all the data, so it has no separate test score.

### BiLSTM (next-day risk, experimental)

Test set of 46 days, split by date (`fire_bilstm_v1_report.json`): accuracy 0.696, precision 0.615, recall 0.800, F1 0.696, ROC-AUC 0.812.

### CNN (fire or no fire in a photo)

A small proof-of-concept model. No evaluation report is committed for it.

## Limits

- The risk model learned from a small dataset from two regions of Algeria in 2012, months June to September. The forest zones shown are in India, and the model has not been validated there.
- The prediction form's default DMC, DC and BUI values are above the ranges in `model_contract.json`.
- Zone risk values in the seed data are samples, not sensor readings.
- Fire spread, danger zones and road risk are decision support estimates, not official evacuation boundaries or closure orders.
- This is not an official warning service. In an emergency, contact your local emergency number.
