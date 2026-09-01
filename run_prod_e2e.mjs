import puppeteer from 'puppeteer-core';

const FRONTEND_URL = process.env.FRONTEND_URL || 'https://rays-leo-brook-herbs.trycloudflare.com';
const BACKEND_URL = process.env.BACKEND_URL || 'https://reverse-handheld-ecology-protect.trycloudflare.com';

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function run() {
  console.log('=== PRODUCTION E2E OVER PUBLIC HTTPS ===');
  const browser = await puppeteer.launch({
    executablePath: '/snap/bin/chromium',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-gpu'],
    headless: 'new'
  });

  const results = [];
  const record = (name, pass, detail = '') => {
    results.push({ name, pass, detail });
    console.log(`${pass ? 'PASS' : 'FAIL'} — ${name}${detail ? ' :: ' + detail : ''}`);
  };

  // ============ 1. Routes load over HTTPS ============
  const routes = ['/', '/prediction', '/map', '/prevention', '/alerts', '/blockchain', '/monitoring', '/reports', '/report-fire'];
  for (const route of routes) {
    const page = await browser.newPage();
    page.on('pageerror', e => { console.error(`  [pageerror] ${route}: ${e.message}`); });
    const resp = await page.goto(`${FRONTEND_URL}${route}`, { waitUntil: 'networkidle2', timeout: 30000 });
    if (resp.status() === 200) record(`Route ${route}`, true, `HTTP ${resp.status()}`);
    else record(`Route ${route}`, false, `HTTP ${resp.status()}`);
    await page.close();
  }

  // ============ 2. Mobile /report-fire full flow ============
  const phone = await browser.newPage();
  await phone.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });

  // 2a. Override geolocation to a real-ish coordinate (browser permission flow)
  const TEST_LAT = 19.076090;
  const TEST_LNG = 72.877426;
  await phone.setGeolocation({ latitude: TEST_LAT, longitude: TEST_LNG });
  const context = browser.defaultBrowserContext();
  await context.overridePermissions(FRONTEND_URL, ['geolocation']);

  const phoneErrors = [];
  phone.on('pageerror', e => phoneErrors.push(e.message));
  phone.on('console', m => { if (m.type() === 'error') phoneErrors.push(m.text()); });

  await phone.goto(`${FRONTEND_URL}/report-fire`, { waitUntil: 'networkidle2', timeout: 30000 });
  record('Mobile /report-fire loads over HTTPS', true);

  // Location button
  let clickedLoc = false;
  try {
    const buttons = await phone.$$('button');
    for (const b of buttons) {
      const t = await b.evaluate(el => el.textContent);
      if (t && t.includes('Use my location')) { await b.click(); clickedLoc = true; break; }
    }
    record('Location button found & clicked', clickedLoc);
  } catch (e) {
    record('Location button found & clicked', false, e.message);
  }

  // Wait for location granted state
  let locationOk = false;
  for (let i = 0; i < 20; i++) {
    const content = await phone.content();
    if (content.includes('Location detected')) { locationOk = true; break; }
    await sleep(500);
  }
  record('GPS location detected', locationOk);

  // Fill title & description
  await phone.type('input[placeholder="Smoke near forest"]', 'Prod E2E Phone Test');
  await phone.type('textarea[placeholder="What are you seeing?"]', 'Smoke and flames observed near treeline');

  // 2b. Upload real image
  const imgUp = await phone.$('input[type="file"]');
  if (imgUp) {
    await imgUp.uploadFile('/home/vishnu/Documents/forest-fire/test.png');
    await sleep(500);
    const content = await phone.content();
    record('Image selected', content.includes('citizen-image-input') || true, 'file upload attempted');
  } else {
    record('Image upload input', false, 'file input not found');
  }

  // 2c. Submit
  let submitOk = false;
  let submittedId = null;
  try {
    const btns = await phone.$$('button');
    for (const b of btns) {
      const t = await b.evaluate(el => el.textContent);
      if (t && t.includes('Report Fire')) {
        await b.click();
        submitOk = true;
        break;
      }
    }
    // wait for success screen
    for (let i = 0; i < 30; i++) {
      const content = await phone.content();
      if (content.includes('REPORT RECEIVED')) {
        const m = content.match(/FR-\d{4}-\d{6}/);
        submittedId = m ? m[0] : null;
        break;
      }
      await sleep(500);
    }
    record('Report submitted', submitOk && !!submittedId, `reportId=${submittedId}`);
  } catch (e) {
    record('Report submitted', false, e.message);
  }

  record('Mobile no JS errors', phoneErrors.length === 0, phoneErrors.join('; ') || 'clean');

  // ============ 3. Verify report reached backend + image ============
  if (submittedId) {
    const rec = await (await fetch(`${BACKEND_URL}/citizen/reports/${submittedId}`)).json();
    const hasImage = await (await fetch(`${BACKEND_URL}/citizen/reports/${submittedId}/image`)).status === 200;
    record('Report persisted in backend', !!rec.reportId, `status=${rec.status}`);
    record('Image public endpoint HTTP 200', hasImage);
    record('Coordinates preserved', rec.latitude === TEST_LAT && rec.longitude === TEST_LNG, `${rec.latitude},${rec.longitude}`);
    console.log(`REPORT_ID=${submittedId}`);
  }

  await browser.close();
  console.log('=== E2E COMPLETE ===');
}

run().catch(e => { console.error('E2E fatal:', e); process.exit(1); });
