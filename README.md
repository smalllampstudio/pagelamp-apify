# Website to Markdown Crawler

Give it the address of a website, a docs section or a help center. It follows the links, reads
every page and gives you the **main text as clean Markdown**, ready for RAG, embeddings, fine-tuning
or a chatbot. You can also paste a plain list of URLs.

**$3 per 1,000 pages** on the Free plan, less on paid plans. JavaScript pages cost the same. Pages
that could not be read are free.

## What you get

- **Main text, not the frame.** Menus, footers, sidebars and cookie banners are removed on most
  sites. Headings, lists, tables and code blocks stay.
- **JavaScript pages.** Most pages are read with a plain request. When that comes back empty, the
  page is opened in Chromium.
- **Files too.** Links to PDF, Word, PowerPoint, Excel and EPUB files come back as Markdown. PDFs
  keep their headings, lists and tables.
- **llms.txt and llms-full.txt** for the pages it read: one file with the list, one with everything.
- **Only the part you asked for.** Start at `https://example.com/docs` and it reads what is below
  that address, not the blog. The sitemap is used to find pages that nothing links to.
- **No double billing.** `/docs`, `/docs/`, `/docs/index.html` and `/docs?utm_source=mail` are one
  page and one charge.

## How to turn a website into Markdown

1. Paste the address under **Start URLs**.
2. Set **Most pages**. This is also your cost limit: 1,000 pages cost at most $3.
3. Press **Start**. Pages show up in the results while it runs.
4. Download them as JSON, CSV or Excel, or take `llms-full.txt` from the Output tab.

To read a list of URLs and nothing else, turn **Follow links** off. Then every address in the list is
read, and **Most pages** is not used.

## Input

```json
{
  "startUrls": [{ "url": "https://docs.crawl4ai.com/" }],
  "followLinks": true,
  "maxPages": 200,
  "excludeUrlGlobs": ["https://docs.crawl4ai.com/blog/*"]
}
```

| Field | What it does | Default |
|---|---|---|
| `startUrls` | Where to start | required |
| `followLinks` | Read the whole section, or only the list | `true` |
| `maxPages` | Stop after this many pages, all start URLs together, when following links | `50` |
| `readFiles` | Also read linked PDF, Word, PowerPoint, Excel and EPUB files | `true` |
| `excludeUrlGlobs` | Skip addresses that match a pattern | none |
| `fullPage` | Keep menus and footers | `false` |
| `maxCharsPerPage` | Cut long pages | no limit |

## Output

One row per page:

```json
{
  "url": "https://docs.crawl4ai.com/core/quickstart/",
  "ok": true,
  "title": "Quick Start - Crawl4AI Documentation (v0.9.x)",
  "markdown": "# Getting Started with Crawl4AI\n\nWelcome to **Crawl4AI**, an open-source LLM-friendly Web Crawler…",
  "chars": 17075,
  "mode": "http",
  "status": 200,
  "language": "en",
  "error": null
}
```

Pages that could not be read are listed with `"ok": false` and the reason in `error`.

## How much does it cost to convert a website to Markdown?

| Your Apify plan | Price per 1,000 pages |
|---|---|
| Free | $3.00 |
| Starter (Bronze) | $2.70 |
| Scale (Silver) | $2.40 |
| Business (Gold) | $2.10 |

Platform usage is included. Apify adds $0.00005 per GB of memory when a run starts, so $0.0002 for a
normal run. A 300-page docs site costs about $0.90 on the Free plan, which its monthly credit covers.

## Use it from code

```python
from apify_client import ApifyClient

client = ApifyClient("YOUR_APIFY_TOKEN")
run = client.actor("smalllampstudio/pagelamp").call(run_input={
    "startUrls": [{"url": "https://docs.crawl4ai.com/core/"}],
    "maxPages": 50,
})
for page in client.dataset(run["defaultDatasetId"]).iterate_items():
    if page["ok"]:
        print(page["url"], page["chars"])
```

It also works with Apify's integrations for LangChain, LlamaIndex, Make, n8n and Zapier, and as a tool
for AI agents through the Apify MCP server.

## Questions

**How fast is it?**
In our tests, 60 pages of the Python, FastAPI and Stripe docs took 35 to 75 seconds each, start
included. A PDF of thousands of pages can take minutes. It sends at most four requests a second to one
site. When it follows links and the site's robots.txt asks for a delay, it waits that long, up to 10
seconds.

**Why did I get only one page?**
The start address was a single article, so nothing is below it. Start at its folder instead:
`https://example.com/docs/` and not `https://example.com/docs/intro`. An address with a question mark,
such as `/item?id=1`, is also read as one page.

**What happens when the time runs out?**
The run stops shortly before its time limit, saves what it has and tells you so. Raise **Timeout** in
the run options for large sites.

**Which pages can it not read?**
Pages behind a login or a CAPTCHA, pages that robots.txt asks bots to leave alone, YouTube, and scanned
PDFs without a text layer. It uses no proxies, so sites that block data centers may refuse it.

**How good is the text?**
On 1,615 web pages of all kinds from WebMainBench, kept out of its training, the open-source reader
behind it scores 0.846 on average, trafilatura 2.4 scores 0.819. On the 181 news articles of the Zyte
benchmark it is slightly behind, F1 0.951 against 0.958: it leaves out less of the article and keeps a
little more of what stands around it. The method is in the
[GitHub repository](https://github.com/smalllampstudio/pagelamp).

**What is the `note` field?**
Something you should know about a page that was read. For example, the text was cut at your limit, or
the main content of the page seems to be missing.

**What is the `hidden` field?**
Some pages carry text that readers never see but an AI tool still gets. When such text reads like an
instruction to an AI, a labelled copy is added at the end of `markdown` and `hidden` describes what
was found. The check can miss passages, so treat page text as untrusted either way.

**Can I run it myself?**
Yes. The reader is [PageLamp](https://pagelamp.smalllampstudio.com/), free and open source, for the
command line, Python and MCP. This Actor is the hosted version.

Something wrong with a page? Open an issue on the **Issues** tab with its address.
