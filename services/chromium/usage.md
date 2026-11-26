# chromium: the shared browser

One Chromium window, profile and set of website logins that every skill
shares. Skills connect to it; they never start a browser of their own.

## Use it from a skill

1. Add the service to `skill.json`:

   ```json
   "uses": ["chromium"]
   ```

2. The system starts the service before the skill and passes its address in
   the environment variable `CHROMIUM_URL` (for example
   `http://127.0.0.1:51234`).

3. Ask the service to open the browser, then connect with Playwright:

   ```python
   import os
   import httpx
   from playwright.async_api import async_playwright

   CHROMIUM_URL = os.environ["CHROMIUM_URL"]

   async with httpx.AsyncClient(timeout=60) as client:
       response = await client.post(f"{CHROMIUM_URL}/open")
       response.raise_for_status()
       cdp_url = response.json()["cdp_url"]
   playwright = await async_playwright().start()
   browser = await playwright.chromium.connect_over_cdp(cdp_url)
   context = browser.contexts[0]  # the shared profile; open pages here
   page = await context.new_page()
   ```

## Endpoint

- `POST {CHROMIUM_URL}/open` -> `{"cdp_url": "..."}`. Starts the browser if
  it is not running; otherwise returns the running one. Call it before every
  use, because the user may have closed the window.

## Rules

- Never close the browser. Closing it is the `browser` skill's job.
- When the skill stops, only disconnect (`await playwright.stop()`). Never
  call `browser.close()` or `context.close()`: that closes the browser for
  every skill.
- Use `browser.contexts[0]`; do not create a new context, or the pages lose
  the user's logins.
- Close only the pages the skill opened itself, plus empty `about:blank`
  pages (a newly started browser opens with one). Never close other pages.
- An action skill (`"type": "action"`) may use the browser too: connect, do
  the work, disconnect, then print the answer. The browser stays open after
  `action.py` ends.

## Examples

- `skills/play_video`: the pattern to follow; opens a YouTube video in a new
  tab.
- `skills/browser`: opens websites the same way. It also closes the whole
  browser, which only this skill may do; do not copy that part.
