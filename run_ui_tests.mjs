import puppeteer from 'puppeteer-core';
import fs from 'fs';
import path from 'path';

const ARTIFACT_DIR = '/home/vishnu/.gemini/antigravity/brain/957f7c0f-d2e1-427b-ad51-0f79b09ea8b7';

async function run() {
  console.log("Starting E2E Verification...");
  
  const browser = await puppeteer.launch({
    executablePath: '/snap/bin/chromium',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-gpu']
  });

  const routes = [
    { name: 'Home', path: '/' },
    { name: 'Prediction', path: '/prediction' },
    { name: 'Map', path: '/map' },
    { name: 'Prevention', path: '/prevention' },
    { name: 'Alerts', path: '/alerts' },
    { name: 'Blockchain', path: '/blockchain' },
    { name: 'Monitoring', path: '/monitoring' },
    { name: 'Reports', path: '/reports' },
    { name: 'ReportFire', path: '/report-fire' },
    { name: 'MapZoneQuery', path: '/map?zone=F-102' }
  ];

  const results = [];

  for (const route of routes) {
    console.log(`Verifying route: ${route.path}`);
    const page = await browser.newPage();
    
    // Set viewport to 1280x800 for desktop
    await page.setViewport({ width: 1280, height: 800 });

    const errors = [];
    const consoleLogs = [];

    page.on('console', msg => {
      consoleLogs.push({ type: msg.type(), text: msg.text() });
      if (msg.type() === 'error') {
        console.error(`[Browser Console Error] on ${route.path}: ${msg.text()}`);
      }
    });

    page.on('pageerror', err => {
      errors.push(err.toString());
      console.error(`[Browser Page Error] on ${route.path}: ${err.toString()}`);
    });

    try {
      const response = await page.goto(`http://localhost:5173${route.path}`, {
        waitUntil: 'networkidle0',
        timeout: 20000
      });

      const status = response.status();
      
      // Wait extra time for React app/Map to load fully
      await new Promise(r => setTimeout(r, 4000));

      // Capture desktop screenshot
      const filename = `route_${route.name.toLowerCase()}.png`;
      await page.screenshot({ path: path.join(ARTIFACT_DIR, filename) });
      console.log(`Screenshot saved to ${filename}`);

      // Basic DOM inspection
      const hasBlankScreen = await page.evaluate(() => {
        const root = document.getElementById('root');
        return !root || root.innerHTML.trim() === '';
      });

      results.push({
        name: route.name,
        path: route.path,
        status,
        hasBlankScreen,
        consoleErrors: consoleLogs.filter(l => l.type === 'error').map(l => l.text),
        pageErrors: errors,
        pass: status === 200 && !hasBlankScreen && errors.length === 0
      });

    } catch (err) {
      console.error(`Error on route ${route.path}:`, err);
      results.push({
        name: route.name,
        path: route.path,
        status: 'FAILED',
        hasBlankScreen: true,
        consoleErrors: [],
        pageErrors: [err.toString()],
        pass: false
      });
    } finally {
      await page.close();
    }
  }

  // Verification of specific overlays on Map
  try {
    console.log("Toggling map overlays...");
    const page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 800 });
    await page.goto('http://localhost:5173/map', { waitUntil: 'networkidle0' });
    await new Promise(r => setTimeout(r, 4000));

    // Toggle Satellite Fires overlay
    console.log("Toggling Satellite Fires...");
    await page.evaluate(() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const btn = buttons.find(b => b.textContent.includes('Satellite Fires'));
      if (btn) btn.click();
    });
    await new Promise(r => setTimeout(r, 3000));
    await page.screenshot({ path: path.join(ARTIFACT_DIR, 'empty_satellite_fires_state.png') });

    // Untoggle Satellite Fires and toggle Active Incidents
    console.log("Toggling Active Incidents...");
    await page.evaluate(() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const firesBtn = buttons.find(b => b.textContent.includes('Satellite Fires'));
      if (firesBtn && firesBtn.textContent.includes('●')) firesBtn.click();
      
      const incBtn = buttons.find(b => b.textContent.includes('Active Incidents'));
      if (incBtn) incBtn.click();
    });
    await new Promise(r => setTimeout(r, 3000));
    await page.screenshot({ path: path.join(ARTIFACT_DIR, 'empty_active_incidents_state.png') });

    // Untoggle Active Incidents and toggle Emergency Units
    console.log("Toggling Emergency Units...");
    await page.evaluate(() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const incBtn = buttons.find(b => b.textContent.includes('Active Incidents'));
      if (incBtn && incBtn.textContent.includes('●')) incBtn.click();
      
      const unitsBtn = buttons.find(b => b.textContent.includes('Emergency Units'));
      if (unitsBtn) unitsBtn.click();
    });
    await new Promise(r => setTimeout(r, 3000));
    await page.screenshot({ path: path.join(ARTIFACT_DIR, 'empty_emergency_units_state.png') });

    await page.close();
  } catch (e) {
    console.error("Error during map overlay toggles:", e);
  }

  // Verification of Mobile Viewports
  const mobileSizes = [
    { width: 390, height: 844, name: '390x844' },
    { width: 412, height: 915, name: '412x915' },
    { width: 768, height: 1024, name: '768x1024' }
  ];

  for (const size of mobileSizes) {
    console.log(`Verifying mobile responsiveness at ${size.name}...`);
    
    // We will test /report-fire, /reports, / and /map
    const mobileRoutes = [
      { name: 'Home', path: '/' },
      { name: 'Map', path: '/map' },
      { name: 'Reports', path: '/reports' },
      { name: 'ReportFire', path: '/report-fire' }
    ];

    for (const route of mobileRoutes) {
      const page = await browser.newPage();
      await page.setViewport({ width: size.width, height: size.height, isMobile: true, hasTouch: true });
      try {
        await page.goto(`http://localhost:5173${route.path}`, { waitUntil: 'networkidle0' });
        await new Promise(r => setTimeout(r, 3000));
        
        const filename = `mobile_${size.name}_${route.name.toLowerCase()}.png`;
        await page.screenshot({ path: path.join(ARTIFACT_DIR, filename) });
        console.log(`Saved mobile screenshot: ${filename}`);
      } catch (err) {
        console.error(`Error loading ${route.path} on ${size.name}:`, err);
      } finally {
        await page.close();
      }
    }
  }

  // Save the E2E verification results
  fs.writeFileSync(
    path.join(ARTIFACT_DIR, 'e2e_results.json'),
    JSON.stringify(results, null, 2)
  );
  console.log("E2E Verification Complete!");
  await browser.close();
}

run().catch(console.error);
