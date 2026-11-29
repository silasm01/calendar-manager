"""Show how the SameSystem schedule page marks your row and your shifts.

    docker compose exec scraper python -m calmanage_scraper.inspect_page

It logs in, opens the schedule like the scraper, waits, and prints:
- every element whose attributes contain your employee ID (tag, attributes,
  the tags and classes of its parents, and its first children),
- the data-test-id values on the page that look like schedule parts.

It prints no names of other people. It prints the text of elements inside
your own row (your shift times), cut to 60 characters.
"""

import json
import os

from .samesystem import SameSystemConfig

JS = r"""
(emp) => {
  const short = (v) => (v || '').length > 80 ? v.slice(0, 80) + '…' : v;
  const attrs = (el) => Object.fromEntries([...el.attributes].map(a => [a.name, short(a.value)]));
  const label = (el) => el.tagName.toLowerCase()
    + (el.id ? '#' + el.id.slice(0, 40) : '')
    + (el.classList.length ? '.' + [...el.classList].slice(0, 4).join('.') : '');
  const hits = [];
  for (const el of document.querySelectorAll('*')) {
    if ([...el.attributes].some(a => a.value.includes(emp))) {
      const parents = [];
      for (let p = el.parentElement, i = 0; p && i < 6; p = p.parentElement, i++) parents.push(label(p));
      const kids = [...el.querySelectorAll('*')].filter(k => k.attributes.length).slice(0, 12).map(k => ({
        el: label(k), attrs: attrs(k), text: (k.children.length ? '' : (k.innerText || '').trim().slice(0, 60))
      }));
      hits.push({ el: label(el), attrs: attrs(el), parents, children: kids });
      if (hits.length >= 8) break;
    }
  }
  const testIds = {};
  for (const el of document.querySelectorAll('[data-test-id]')) {
    const v = el.getAttribute('data-test-id').replace(/\d{4}-\d{2}-\d{2}/g, 'DATE').replace(/\d{3,}/g, 'N');
    if (/shift|calendar|schedule|employee|row|cell|day/i.test(v)) testIds[v] = (testIds[v] || 0) + 1;
  }
  const iframes = [...document.querySelectorAll('iframe')].map(f => f.getAttribute('src') || '(no src)');
  return { path: location.pathname, hits, testIds, iframes, tables: document.querySelectorAll('table').length };
}
"""


def main() -> int:
    from playwright.sync_api import sync_playwright

    cfg = SameSystemConfig.from_env()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=cfg.headless, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.set_default_timeout(cfg.timeout_ms)
        try:
            page.goto(cfg.login_url)
            page.fill('input[name="user_session[email]"]', cfg.email)
            page.fill('input[name="user_session[password]"]', cfg.password)
            page.click("button[type=submit]")
            page.wait_for_load_state("networkidle")
            page.hover("text=Vagtplan")
            page.click("text=Hele perioden")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(8000)  # the new page draws the schedule after loading
            info = page.evaluate(JS, cfg.employee_id)
            for frame in page.frames[1:]:
                try:
                    sub = frame.evaluate(JS, cfg.employee_id)
                    if sub["hits"] or sub["testIds"]:
                        info.setdefault("frames", []).append(sub)
                except Exception:  # noqa: BLE001
                    pass
            print(json.dumps(info, indent=1, ensure_ascii=False))
            if cfg.debug_dir:
                page.screenshot(path=str(cfg.debug_dir / "inspect.png"), full_page=True)
                print(f"screenshot: {cfg.debug_dir / 'inspect.png'}")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
