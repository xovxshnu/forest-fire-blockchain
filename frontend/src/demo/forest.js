// The backend's random forest (app/ml/predict.py), running in the browser.
// data/model.json is written by frontend/scripts/export_demo_model.py.
import model from './data/model.json'

export function fireProbability(input) {
  // scikit-learn compares float32 inputs against its split thresholds.
  const x = model.features.map((name) => Math.fround(input[name]))
  let sum = 0
  for (const tree of model.trees) {
    let node = 0
    while (tree.l[node] !== -1) node = x[tree.f[node]] <= tree.t[node] ? tree.l[node] : tree.r[node]
    sum += tree.p[node]
  }
  return sum / model.trees.length
}

// Python's round(x, 2): exact ties (odd multiples of 0.125) go to the even digit.
function round2(x) {
  if ((x * 8) % 2 === 1) {
    const low = Math.floor(x * 100)
    return (low % 2 === 0 ? low : low + 1) / 100
  }
  return Number(x.toFixed(2))
}

export function predictFire(input) {
  const p = fireProbability(input)
  return {
    fireProbability: round2(p),
    predictedClass: p >= 0.5 ? 'fire' : 'not fire',
    riskLevel: p < 0.2 ? 'LOW' : p < 0.5 ? 'MEDIUM' : p < 0.75 ? 'HIGH' : 'CRITICAL',
  }
}

export const FEATURES = model.features
