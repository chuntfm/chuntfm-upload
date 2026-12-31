// Checks that the tests of both pages share.
import { expect } from "@playwright/test";

export const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "wcag2aaa", "best-practice"];

// Every visible control is at least 44 x 44 px. Links inside a sentence are exempt.
export const smallTargets = (page) => page.evaluate(() =>
  [...document.querySelectorAll("button, input, select, textarea, summary, a[href]")]
    .filter((el) => el.checkVisibility() && !el.matches(".skip-link:not(:focus)"))
    .filter((el) => el.tagName !== "A" || el.parentElement.textContent.trim() === el.textContent.trim())
    .map((el) => {
      const { width, height } = el.getBoundingClientRect();
      return { name: el.id || el.className || el.textContent, width, height };
    })
    .filter(({ width, height }) => width < 43.99 || height < 43.99)
    .map(({ name, width, height }) => `${name}: ${width.toFixed(1)} x ${height.toFixed(1)}`));

export async function expectNoSidewaysScrolling(page) {
  const { scroll, client, wide } = await page.evaluate(() => {
    const root = document.documentElement;
    return {
      scroll: root.scrollWidth,
      client: root.clientWidth,
      wide: [...document.querySelectorAll("body *")]
        .filter((el) => el.checkVisibility() && el.getBoundingClientRect().right > root.clientWidth + 0.5)
        .map((el) => el.id || el.className || el.tagName)
    };
  });
  expect(scroll, `too wide: ${wide.join(", ")}`).toBeLessThanOrEqual(client);
}

// Text spacing of WCAG 1.4.12. A constructed style sheet is not blocked by the security policy.
export const addTextSpacing = (page) => page.evaluate(() => {
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(`
    * { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; }
    p { margin-bottom: 2em !important; }`);
  document.adoptedStyleSheets = [sheet];
});

// Describes the focused element. Remembers it, to compare its place with the next one.
export const inspectFocus = (page) => page.evaluate(() => {
  const el = document.activeElement;
  const box = el.getBoundingClientRect();
  // Buttons draw the ring around what is visible of them, on their ::before box.
  // The handles of the cut draw it around their flag.
  const ring = [getComputedStyle(el), getComputedStyle(el, "::before"), ...[...el.querySelectorAll(":scope > rect")].map((flag) => getComputedStyle(flag))]
    .some((style) => style.content !== "none" && style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0);
  const before = window.lastFocus;
  // The panel on the right scrolls by itself, so places are compared within one pane or group.
  const panel = el.closest(".side");
  const list = el.closest("nav");
  // Start and End are two columns, each read from top to bottom.
  const column = el.closest(".player .columns > .field")?.querySelector("input").id;
  const pane = column ?? panel?.id ?? (list ? "list" : el.closest(".title-bar, .actions, footer, header") ? "bars" : el.closest(".part")?.id || "middle");
  const y = panel ? box.top - panel.getBoundingClientRect().top + panel.querySelector(".side-body").scrollTop : box.top + scrollY + (el.closest("#detail")?.scrollTop ?? 0);
  const result = {
    name: el.id || el.className || el.tagName,
    isBody: el === document.body,
    visible: el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) &&
      box.width > 1 && box.height > 1 &&
      box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth,
    // Chrome draws its own ring around the calendar button inside the date field. The page cannot see it.
    outline: (el.id === "date" && !el.matches(":focus")) || ring,
    same: before?.el === el,
    laterInPage: !before?.el.isConnected || Boolean(before.el.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING),
    lowerOnScreen: !before || before.pane !== pane || y + box.height > before.y
  };
  window.lastFocus = { el, y, pane };
  return result;
});

// Presses Tab until the wanted element has the focus, and checks every stop on the way.
export async function tabTo(page, selector, key = "Tab") {
  for (let i = 0; i < 60; i += 1) {
    await page.keyboard.press(key);
    const focus = await inspectFocus(page);
    expect(focus, `focus after ${key} on the way to ${selector}`).toMatchObject({ isBody: false, visible: true, outline: true });
    if (key === "Tab" && !focus.same) {
      expect(focus, "tab order follows the page order").toMatchObject({ laterInPage: true, lowerOnScreen: true });
    }
    if (await page.evaluate((s) => document.activeElement.matches(s), selector)) return;
  }
  throw new Error(`${selector} cannot be reached with ${key}`);
}
