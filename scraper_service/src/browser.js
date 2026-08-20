let browserInstance = null;
let launchFn = null;

async function getLaunch() {
  if (!launchFn) {
    const mod = await import('cloakbrowser/puppeteer');
    launchFn = mod.launch;
  }
  return launchFn;
}

async function getBrowser() {
  if (!browserInstance || !browserInstance.isConnected()) {
    const launch = await getLaunch();
    console.log('[CLOAK] Starting...');
    browserInstance = await launch({
      headless: true,
      humanize: true,
    });
    console.log('[CLOAK] Browser launched');
  }
  return browserInstance;
}

async function createPage() {
  const browser = await getBrowser();
  const page = await browser.newPage();
  console.log('[CLOAK] Page created');
  await page.setViewport({ width: 1280, height: 800 });
  return page;
}

async function closeBrowser() {
  if (browserInstance) {
    await browserInstance.close();
    browserInstance = null;
  }
}

module.exports = {
  getBrowser,
  createPage,
  closeBrowser,
};
