# PageLamp: web pages and docs sites to Markdown

Give it page URLs and get each page's main text back as Markdown, without menus, footers or
cookie banners. Turn on **Whole site** to read a documentation section and get `llms.txt` and
`llms-full.txt` for it.

It is the hosted version of [PageLamp](https://github.com/smalllampstudio/pagelamp), an
open-source reader you can also run for free on your own machine.

## What it reads

- Articles, blogs, news and docs pages. On the Zyte article-extraction benchmark the main-text
  extraction scores F1 0.955 (details in the GitHub repo).
- Pages drawn by JavaScript, using headless Chromium only when the plain request comes back
  empty.
- PDF, Word, PowerPoint, Excel, EPUB, JSON, CSV and RSS/Atom links.
- Docs sites that serve their own Markdown: it uses that directly.

## Price

| Event | Price |
|---|---|
| Page read with a plain request | $1.00 per 1,000 pages |
| Page that needed a browser | $2.00 per 1,000 pages |

Pages that fail (robots.txt refusal, 404, CAPTCHA) are listed in the results and not charged.

## What it will not do

It reads robots.txt and skips pages a site asks bots not to read. It stops at CAPTCHAs and
"checking your browser" pages and does not try to get past them. It does not use proxies.

## Output

One dataset item per page: `url`, `ok`, `title`, `mode` (how it was fetched), `markdown`,
`chars`, `description`, `author`, `published`, `error`. In Whole site mode, `llms.txt` and
`llms-full.txt` are saved in the run's key-value store.
