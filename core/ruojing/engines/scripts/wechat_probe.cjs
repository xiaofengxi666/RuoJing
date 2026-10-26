// Executed by a configured local Node.js; vendor package is installed separately.
const fs = require('node:fs');
const [modulePath, port, pagePath, reportPath, screenshotPath, token, seconds] = process.argv.slice(2);
const report = { token, ok: false, page: null, errors: [], logs: [] };
let miniProgram;
(async () => {
  try {
    const automator = require(modulePath);
    miniProgram = await automator.connect({ wsEndpoint: `ws://127.0.0.1:${port}` });
    miniProgram.on('exception', error => { if (report.errors.length < 50) report.errors.push(String(error.message || error)); });
    miniProgram.on('console', event => { if (report.logs.length < 200) report.logs.push(event); });
    // Re-enter after attaching listeners so the observed page load belongs to this run.
    await miniProgram.reLaunch('/' + pagePath);
    await new Promise(resolve => setTimeout(resolve, Number(seconds) * 1000));
    const page = await miniProgram.currentPage();
    report.page = page && page.path;
    if (!page || page.path !== pagePath) throw new Error('目标页面未运行');
    await miniProgram.screenshot({ path: screenshotPath });
    report.ok = report.errors.length === 0 && fs.statSync(screenshotPath).size > 0;
  } catch (error) {
    report.errors.push(String(error.stack || error));
  } finally {
    if (miniProgram) {
      try { await miniProgram.disconnect(); } catch (error) { report.logs.push(String(error)); }
    }
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));
    process.exitCode = report.ok ? 0 : 1;
  }
})();
