const express = require('express');
const bodyParser = require('body-parser');
const cors = require('cors');
const { searchUrls } = require('./src/search_provider');
const { extractCompanyData } = require('./src/extractor');
const { createPage } = require('./src/browser');

const app = express();
const PORT = process.env.PORT || 3000;

app.use(cors());
app.use(bodyParser.json());

// Health Check Endpoint
app.get('/health', (req, res) => {
  res.json({ status: 'ok', service: 'puppeteer-scraper-service' });
});

// Single Page HTML Fetch Endpoint (Puppeteer Stealth)
app.post('/api/fetch_page', async (req, res) => {
  const { url } = req.body;

  if (!url) {
    return res.status(400).json({ error: 'Missing required parameter: url' });
  }

  const page = await createPage();
  try {
    console.log(`[PUPPETEER FETCH] Loading page: ${url}`);
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 20000 });
    const html = await page.content();
    res.json({ url, status: 200, html });
  } catch (err) {
    console.error(`[PUPPETEER FETCH ERROR] ${url}:`, err.message);
    res.status(500).json({ error: err.message });
  } finally {
    await page.close();
  }
});

// Search & Candidate Extraction Endpoint
app.post('/api/scrape', async (req, res) => {
  const { query, page_num = 1, limit = 10 } = req.body;

  if (!query) {
    return res.status(400).json({ error: 'Missing required parameter: query' });
  }

  console.log(`[API /api/scrape] Query: "${query}", Page: ${page_num}, Limit: ${limit}`);

  try {
    const urls = await searchUrls(query, page_num, limit);
    console.log(`[API /api/scrape] Found ${urls.length} candidate search result URLs.`);

    const candidates = [];
    for (const url of urls) {
      const candidate = await extractCompanyData(url);
      if (candidate) {
        candidates.push(candidate);
      }
    }

    res.json({
      query,
      page_num,
      urls_found: urls.length,
      candidates_count: candidates.length,
      candidates,
    });
  } catch (err) {
    console.error('[API /api/scrape ERROR]', err);
    res.status(500).json({ error: err.message });
  }
});

app.listen(PORT, '0.0.0.0', () => {
  console.log(`🚀 Puppeteer Scraper Service running on port ${PORT}`);
});
