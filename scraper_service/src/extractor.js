const { createPage } = require('./browser');

function isInvalidTitle(title) {
  if (!title) return true;
  const t = title.toLowerCase().trim();
  const badPatterns = [
    /^top\b/, /^best\b/, /^list of\b/, /startups to watch/, /funded by/,
    /startup list/, /companies hiring/, /job opportunities/, /directory/,
    /careers/, /vacancies/, /internships/, /opportunity/, /employers/,
    /checking your browser/, /just a moment/, /attention required/, /enable cookies/
  ];
  return badPatterns.some((pattern) => pattern.test(t));
}

async function extractCompanyData(targetUrl) {
  const page = await createPage();
  let companyData = null;

  try {
    console.log(`[NODE EXTRACTOR] VISITING COMPANY URL: ${targetUrl}`);
    console.log(`[CLOAK] Navigating: ${targetUrl}`);
    await page.goto(targetUrl, { waitUntil: 'networkidle2', timeout: 20000 });

    const pageData = await page.evaluate(() => {
      const title = document.title || '';
      const text = document.body ? document.body.innerText : '';
      
      // JSON-LD Organization parsing
      let jsonldOrg = null;
      const scripts = Array.from(document.querySelectorAll('script[type="application/ld+json"]'));
      for (const script of scripts) {
        try {
          const json = JSON.parse(script.textContent);
          const items = Array.isArray(json) ? json : json['@graph'] ? json['@graph'] : [json];
          for (const item of items) {
            const type = Array.isArray(item['@type']) ? item['@type'] : [item['@type']];
            const normTypes = type.map((t) => String(t).toLowerCase());
            if (normTypes.some((t) => ['organization', 'corporation', 'localbusiness'].includes(t))) {
              jsonldOrg = {
                name: item.name,
                url: item.url,
                description: item.description,
                email: item.email,
                telephone: item.telephone,
                numberOfEmployees: item.numberOfEmployees ? (item.numberOfEmployees.value || item.numberOfEmployees) : null,
                addressLocality: item.address ? item.address.addressLocality : null,
              };
              break;
            }
          }
        } catch (e) {}
      }

      // Meta tags fallback
      const metaOgName = document.querySelector('meta[property="og:site_name"]')?.content;
      const metaDescription = document.querySelector('meta[name="description"], meta[property="og:description"]')?.content;

      return {
        title,
        text: text.slice(0, 3000),
        jsonldOrg,
        metaOgName,
        metaDescription,
      };
    });

    const candidateName = pageData.jsonldOrg?.name || pageData.metaOgName || pageData.title.split(/[-|–]/)[0].trim();

    if (!isInvalidTitle(candidateName)) {
      companyData = {
        name: candidateName,
        website: pageData.jsonldOrg?.url || targetUrl,
        domain: new URL(targetUrl).hostname,
        location: pageData.jsonldOrg?.addressLocality || null,
        industry: null,
        description: pageData.jsonldOrg?.description || pageData.metaDescription || null,
        employee_count: pageData.jsonldOrg?.numberOfEmployees || null,
        email: pageData.jsonldOrg?.email || null,
        phone: pageData.jsonldOrg?.telephone || null,
        source_url: targetUrl,
        page_text: pageData.text,
        has_jsonld: Boolean(pageData.jsonldOrg),
      };
      console.log(`[NODE EXTRACTOR] EXTRACTED COMPANY: "${companyData.name}" | Website: ${companyData.website} | Domain: ${companyData.domain}`);
    } else {
      console.log(`[NODE EXTRACTOR] REJECTED TITLE: "${candidateName}" on ${targetUrl} | Reason: Invalid title pattern`);
    }
  } catch (err) {
    console.error(`[NODE EXTRACTOR ERROR] Failed to load ${targetUrl}:`, err.message);
  } finally {
    await page.close();
  }

  return companyData;
}

module.exports = {
  extractCompanyData,
};
