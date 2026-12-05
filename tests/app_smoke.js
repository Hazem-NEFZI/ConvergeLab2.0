// Browser smoke test of the local app (run by tests/test_app.py): every view renders, no console errors,
// no horizontal overflow on a phone-sized screen.  Usage: node app_smoke.js <session url> <failed run dir>
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2];
  const runDir = process.argv[3];
  const browser = await chromium.launch();
  const errors = [];
  for (const [w, hgt, scheme] of [[1280, 900, 'light'], [390, 844, 'dark']]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, colorScheme: scheme });
    const page = await ctx.newPage();
    const overflow = async (view) => {
      const o = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (o > 0) errors.push(`${w}px ${view}: horizontal overflow of ${o}px`);
    };
    page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(`${w}px ${m.type()}: ${m.text()}`); });
    page.on('pageerror', e => errors.push(`${w}px pageerror: ${e.message}`));
    await page.goto(url);
    await page.waitForSelector('.action-card');
    if ((await page.evaluate(() => location.hash)) !== '#/overview') throw new Error('token not removed from the URL');
    await page.goto(url.split('#')[0] + '#/check');
    await page.waitForSelector('text=Block compression, fixed increments (DIRECT)');
    await page.click('text=Block compression, fixed increments (DIRECT)');
    await page.waitForSelector('text=What drives the score', { timeout: 60000 });
    await page.click('text=Preview change');
    await page.waitForSelector('pre.diff');
    await page.keyboard.press('Escape');
    await overflow('check');
    if (await page.$('#overlay')) throw new Error('preview did not close');
    await page.goto(url.split('#')[0] + '#/diagnose');
    await page.fill('#rundir', runDir);
    await page.click('button:has-text("Diagnose")');
    await page.waitForSelector('text=Early warning: what a watcher would have shown', { timeout: 60000 });
    await page.waitForSelector('text=Ranked numerical changes');
    await overflow('diagnose');
    await page.goto(url.split('#')[0] + '#/run');
    await page.waitForSelector('#rundeck');
    await overflow('run');
    await page.goto(url.split('#')[0] + '#/models');
    await page.waitForSelector('text=AUC against baselines (cross-validation)', { timeout: 60000 });
    await overflow('models');
    await page.goto(url.split('#')[0] + '#/about');
    await page.waitForSelector('text=What it never does');
    await page.click('#theme');
    await overflow('about');
    await ctx.close();
  }
  await browser.close();
  if (errors.length) { console.log(errors.join('\n')); process.exit(1); }
  console.log('OK');
})().catch(e => { console.error('FAILED', e); process.exit(1); });
