const { createPage } = require('./browser');

function shouldSkipUrl(url) {
  if (!url) return true;
  const u = url.toLowerCase();
  if (!u.startsWith('http://') && !u.startsWith('https://')) return true;

  const blockedDomains = [
    // Search Engines & Portals
    'google.com', 'bing.com', 'duckduckgo.com', 'yahoo.com', 'yandex.ru',
    // Social Media
    'linkedin.com', 'facebook.com', 'instagram.com', 'twitter.com', 'x.com',
    'reddit.com', 'quora.com', 'youtube.com', 'vimeo.com', 'tiktok.com', 'zhihu.com',
    // Dictionaries & Reference & Aggregators
    'wikipedia.org', 'merriam-webster.com', 'britannica.com', 'dictionary.cambridge.org',
    'dictionary.com', 'thesaurus.com', 'coursera.org', 'udemy.com', 'imdb.com',
    'goodfirms.co', 'clutch.co', 'g2.com', 'capterra.com', 'trustpilot.com',
    // Job Boards
    'indeed.com', 'glassdoor.com', 'naukri.com', 'monster.com', 'ziprecruiter.com',
    'simplyhired.com', 'cybercoders.com',
    // Tourism & Travel
    'visitlondon.com', 'tripadvisor.com', 'booking.com', 'airbnb.com', 'lonelyplanet.com',
    // Non-target Foreign TLDs
    '.go.id', '.id', '.ru', '.cn'
  ];

  return blockedDomains.some((domain) => u.includes(domain));
}

function decodeBingTrackingUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    const encoded = parsed.searchParams.get('u') || parsed.searchParams.get('r');
    if (!encoded) return rawUrl;

    const candidates = [encoded];
    if (/^a\d+/i.test(encoded)) {
      candidates.push(encoded.replace(/^a\d+/i, ''));
    }

    for (const candidate of candidates) {
      try {
        const decoded = Buffer.from(candidate, 'base64').toString('utf8');
        if (/^https?:\/\//i.test(decoded)) return decoded;
      } catch (err) {
        // Ignore invalid tracking payloads.
      }
    }
  } catch (err) {
    // Ignore invalid tracking URLs.
  }
  return rawUrl;
}

async function searchUrls(query, pageNum = 1, limit = 10) {
  const page = await createPage();
  const results = [];
  const seen = new Set();

  try {
    const safeQuery = String(query || '').trim();
    const startParam = (pageNum - 1) * 10;
    const googleUrl = `https://www.google.com/search?hl=en&gl=us&gbv=1&num=${Math.max(limit, 10)}&q=${encodeURIComponent(safeQuery)}${startParam > 0 ? `&start=${startParam}` : ''}`;
    const bingUrl = `https://www.bing.com/search?q=${encodeURIComponent(safeQuery)}&first=${startParam + 1}`;

    const collectUrls = async (provider, url, selector, extractor) => {
      console.log(`[${provider.toUpperCase()} SEARCH] Query: "${safeQuery}" | Page: ${pageNum} | Limit: ${limit}`);
      console.log(`[${provider.toUpperCase()} SEARCH] URL: ${url}`);
      console.log(`[CLOAK] Navigating: ${url}`);
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });

      const links = await page.evaluate((pattern) => {
        const anchors = Array.from(document.querySelectorAll(pattern));
        const values = [];
        for (const anchor of anchors) {
          const href = anchor.getAttribute('href');
          if (href) values.push(href);
        }
        return values;
      }, selector);

      for (const raw of links) {
        if (results.length >= limit) break;
        const normalized = extractor(raw);
        if (!normalized || !/^https?:\/\//i.test(normalized)) continue;
        if (seen.has(normalized)) continue;
        seen.add(normalized);
        if (shouldSkipUrl(normalized)) {
          console.log(`[${provider.toUpperCase()} SEARCH FILTER] Skipped: ${normalized}`);
          continue;
        }
        console.log(`[${provider.toUpperCase()} SEARCH RESULT] ${normalized}`);
        results.push(normalized);
      }

      console.log(`[${provider.toUpperCase()} SEARCH] Found ${results.length} organic result URLs.`);
      return results.length >= limit;
    };

    const googleExtractor = (raw) => {
      try {
        const parsed = new URL(raw, 'https://www.google.com');
        return decodeURIComponent(String(parsed.searchParams.get('q') || '')).trim();
      } catch (err) {
        return '';
      }
    };

    const bingExtractor = (raw) => {
      const decoded = decodeBingTrackingUrl(raw);
      if (!decoded) return '';
      try {
        const parsed = new URL(decoded);
        return parsed.href;
      } catch (err) {
        return decoded;
      }
    };

    await page.setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36');
    await page.setExtraHTTPHeaders({
      'Accept-Language': 'en-US,en;q=0.9',
      'Upgrade-Insecure-Requests': '1',
    });

    const googleText = await page.goto(googleUrl, { waitUntil: 'domcontentloaded', timeout: 30000 }).then(() => page.evaluate(() => document.body ? document.body.innerText : ''));
    const googleChallenge = /detected unusual traffic|about this page|sorry.*google/i.test(googleText) || page.url().includes('/sorry/index');

    if (!googleChallenge) {
      console.log('[GOOGLE SEARCH] Google search page loaded, extracting organic URLs.');
      const googleHitLimit = await collectUrls('google', googleUrl, 'a[href*="/url?q="]', googleExtractor);
      if (googleHitLimit) return results.slice(0, limit);
    } else {
      console.log('[GOOGLE SEARCH CHALLENGE] Google returned a bot-check page; falling back to Bing.');
    }

    const bingHitLimit = await collectUrls('bing', bingUrl, 'li.b_algo h2 a[href], li.b_algo h2 a', bingExtractor);
    if (bingHitLimit) return results.slice(0, limit);
    return results.slice(0, limit);
  } catch (err) {
    console.error(`[NODE SEARCH ERROR] Page ${pageNum} failed:`, err.message);
  } finally {
    await page.close();
  }

  console.log(`[NODE SEARCH ENGINE] Page ${pageNum} finished with ${results.length} valid target URLs.`);
  return results.slice(0, limit);
}

module.exports = {
  searchUrls,
  shouldSkipUrl,
};
