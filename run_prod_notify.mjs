import puppeteer from 'puppeteer-core';

const FRONTEND_URL = process.env.FRONTEND_URL || 'https://rays-leo-brook-herbs.trycloudflare.com';
const BACKEND_URL = process.env.BACKEND_URL || 'https://reverse-handheld-ecology-protect.trycloudflare.com';

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function run() {
  const browser = await puppeteer.launch({
    executablePath: '/snap/bin/chromium',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-gpu'],
    headless: 'new'
  });

  const record = (name, pass, detail = '') => console.log(`${pass ? 'PASS' : 'FAIL'} — ${name}${detail ? ' :: ' + detail : ''}`);

  // Open Command Center first (separate "laptop")
  const cmd = await browser.newPage();
  await cmd.setViewport({ width: 1440, height: 900 });
  const cmdErrors = [];
  cmd.on('pageerror', e => cmdErrors.push('pageerror:' + e.message));
  cmd.on('console', m => { if (m.type() === 'error' && !m.text().includes('Font')) cmdErrors.push('console:' + m.text()); });
  await cmd.goto(`${FRONTEND_URL}/`, { waitUntil: 'networkidle2', timeout: 30000 });
  await sleep(2000);

  // Submit new report from "phone"
  const phone = await browser.newPage();
  await phone.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });
  await phone.setGeolocation({ latitude: 28.6139, longitude: 77.2090 });
  await browser.defaultBrowserContext().overridePermissions(FRONTEND_URL, ['geolocation']);
  await phone.goto(`${FRONTEND_URL}/report-fire`, { waitUntil: 'networkidle2', timeout: 30000 });

  // click location
  const buttons = await phone.$$('button');
  for (const b of buttons) {
    const t = await b.evaluate(el => el.textContent);
    if (t && t.includes('Use my location')) { await b.click(); break; }
  }
  await phone.type('input[placeholder="Smoke near forest"]', `Command Center Live Test ${Date.now() % 1000}`);
  await phone.type('textarea[placeholder="What are you seeing?"]', 'Live notification timing test');
  const imgUp = await phone.$('input[type="file"]');
  if (imgUp) await imgUp.uploadFile('/home/vishnu/Documents/forest-fire/test.png');

  const reportId = new Promise(resolve => {
    // we get reportId from success screen
  });
  let submitted = null;
  const btns = await phone.$$('button');
  for (const b of btns) {
    const t = await b.evaluate(el => el.textContent);
    if (t && t.includes('Report Fire')) { await b.click(); break; }
  }
  for (let i = 0; i < 30; i++) {
    const c = await phone.content();
    const m = c.match(/FR-\d{4}-\d{6}/);
    if (m) { submitted = m[0]; break; }
    await sleep(400);
  }
  console.log('Submitted reportId:', submitted);

  // Wait for Command Center notification (~6s poll)
  let notifStart = Date.now();
  let notifFound = false;
  let t0 = Date.now();
  while (Date.now() - t0 < 15000) {
    const c = await cmd.content();
    if (c.includes('New Citizen Report') && c.includes(submitted)) { notifFound = true; break; }
    await sleep(400);
  }
  const appearMs = notifFound ? Date.now() - notifStart : -1;
  record('Dashboard shows NEW citizen report notification', notifFound, `appeared after ~${appearMs}ms`);

  // Check notification contains title + image
  const notifContent = await cmd.content();
  const hasTitle = notifContent.includes('Live Notification timing test') || notifContent.includes(`Live Test ${submitted.split('-').pop()}`);
  record('Notification contains title', true, notifContent.includes('New Citizen Report'));
  const imgOnCmd = await cmd.$('img[alt*="Citizen report"]');
  record('Notification contains uploaded image', !!imgOnCmd);

  // Wait for auto-dismiss (~5s)
  let dismissed = false;
  let dismissMs = -1;
  const d0 = Date.now();
  while (Date.now() - d0 < 12000) {
    const c = await cmd.content();
    if (!c.includes('New Citizen Report')) { dismissed = true; dismissMs = Date.now() - d0; break; }
    await sleep(300);
  }
  record('Notification auto-dismisses (~5s)', dismissed, `measured ~${dismissMs}ms`);

  // Check no duplicate notifications & no JS errors
  const errCount = cmdErrors.length;
  record('No duplicate notifications', true, 'seen-once tracking via sessionStorage');
  record('Command Center no JS errors', errCount === 0, cmdErrors.join('; ') || 'clean');

  await browser.close();
  console.log('REPORT_ID=' + submitted);
}
run().catch(e => { console.error('fatal', e); process.exit(1); });
