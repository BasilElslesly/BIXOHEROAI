# BIXO Web Research MCP

Read-only public web research tools exposed to BIXO through the existing MCP toolset configuration.

## Tools
- `search_public_web(query, max_results=6)`: DuckDuckGo HTML search returning titles, snippets, and source URLs.
- `open_public_webpage(url)`: fetches a public HTTP/HTTPS page and extracts its title and readable text without JavaScript.
- `browse_public_webpage_with_brave(url)`: renders a public page using the installed Brave browser through Playwright, then extracts visible text.

## Safety and limitations
- GET requests only. No login, cookies, form submission, clicking, downloads, JavaScript execution, or external side effects.
- Rejects local/private/reserved IP destinations and revalidates every redirect.
- Limits responses to 1.5 MB, extracted text to 18,000 characters, redirects to four, and search results to eight.
- Search results are discovery leads, not verified facts. BIXO must open relevant sources, cite URLs, compare independent publishers, and state uncertainty.
- Brave is resolved from `BRAVE_EXECUTABLE_PATH`, `brave-browser`, or `brave`; the current device has `/usr/bin/brave-browser`. Playwright runs Brave in an isolated headless context, not in the user's open profile. JavaScript rendering is enabled, while clicks, logins, form submissions, downloads, and external side effects remain disabled. Every browser request is checked against public-address restrictions.

## Wikipedia API
- `search_wikipedia_pages(query, language="ar", limit=5)`: official MediaWiki REST API search.
- `read_wikipedia_article(title, language="ar", max_chars=16000)`: reads article text and returns revision/license metadata.
- Public GET-only endpoints; no API key, login, write, or edit capability. Treat Wikipedia as a starting reference and cross-check consequential claims against primary sources.
