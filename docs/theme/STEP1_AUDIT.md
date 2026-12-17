# Ember & Cream: Step 1 audit

Date: 2026-12-17 · Branch `krish` @ `a2af386` · Backup tag `theme-v1-backup-2026-12-17` (pushed)

Status: **code audit done; screenshots still to come** (see §9).

---

## 1. How RPOS is built (what the master prompt assumed vs. what is here)

| Master prompt assumes | RPOS actually has |
|---|---|
| A food-ordering front end (wishlist, ratings, hero banner, top info strip, "Add" CTA on cards) | A **full-screen operator POS** at `/app/rpos`: 12 screens (Command center, Floors & tables, Reservations, POS, Kitchen display, Bills, Menu, Requests, Purchasing, Reports, Masters, Settings) plus a phone layout for the Flutter WebView |
| Root class `.rpos-app` | Root is **`.rpos`** (`div.rpos` created in `rpos.js:174`). Every rule in `rpos.css` is already scoped under `.rp-*` / `.rpos` |
| Theme loaded via `hooks.py` | `rpos.css` is loaded **only on the POS page**, by `frappe.require([...])` in `rpos.js:20`. `hooks.py` loads only `rpos_guard.css` (12 lines) on all Desk pages |
| `rpos/public/...` | Path is `restaurant_pos/public/...` |
| Tokens to define | `rpos.css` already has 30 `--rp-*` tokens (lines 4–33), but also **219 hard-coded hex values** (75 distinct) and 11 `!important` |
| Poppins | Currently **Inter + IBM Plex Sans Arabic** from Google Fonts (`@import`, line 2). The UI is bilingual: Arabic names use `.ar` / `--rp-ar` |
| Dark mode | None today (the `moon` icon is for prayer times) |

Current look: "Palm green + saffron". The brand colour is `#0e5a4a`, gold `#c8962e`, canvas `#f3f4f1`, and the sidebar is off-white `#fbfbf8` (the v3 sidebar, lines 665–702).

### Master-prompt items with no matching element (skipped; elements can't be added)
Wishlist heart + particle burst · rating stars · hero/promo banner + scallop + Ken Burns · dark top info strip · breadcrumbs on dark · floating settings FAB · per-card "Add" CTA with an arrow (in RPOS, tapping the card adds the item) · custom checkbox draw-in (RPOS uses native checkboxes with `accent-color`; we can recolour them but not draw a custom check without new markup).

### Mapped onto RPOS equivalents
| Prompt element | RPOS element |
|---|---|
| Food card | `.rp-item` (button; `.ph` image, `.bd`, `.nm`, `.pr`, `.sig` badge, `.qtyb` qty badge) |
| Cart count badge | `.rp-item .qtyb`, `.rp-nav .rp-dotn` |
| Order ticket | `.rp-kot` (kitchen), `.rp-line` (cart line), online-order cards |
| Order panel (cream) | `.rp-cart`, `.rp-cart-f` |
| Category chip | `.rp-pill` (+ `.on`) |
| Sidebar item | `.rp-side .rp-nav` (+ `.on`, `.rp-dotn`) |
| Segmented | `.rp-seg`, `.rp-perseg` |
| Payment option | `.rp-opt`, `.rp-type`, `.rp-pay2` blocks |
| Qty stepper | `.rp-qty` |
| Totals | `.rp-total b`, `.rp-sum .gt`, `.rp-kstrip b`, `.rp-kpi b` |
| Status badge | `.rp-badge.*`, `.rp-hpill.*`, table states `.rp-pt.* / .rp-tcard.*`, KOT states `.rp-kot.*` |
| Toolbar strip | `.rp-toolbar`, `.rp-floorbar`, `.rp-menu-top` |
| Modal | RPOS's own `.rp-modal-bg / .rp-modal` (not Frappe's) |
| Toast | RPOS's own `.rp-toast` |

---

## 2. Proposed architecture

```
restaurant_pos/public/css/rpos-theme/
  tokens.css            remaps --rp-* to Ember & Cream roles + defines the new tokens; light + dark
  base.css              fonts (self-hosted woff2), canvas, selection, scrollbars, focus ring
  surfaces.css          sidebar, top bar, cards, cream panels, elevation
  components.css        every .rp-* control, all states
  motion.css            easing, keyframes, hover system, reduced-motion
  frappe-overrides.css  msgprint/confirm dialogs, freeze overlay, scoped to the POS route
restaurant_pos/public/fonts/                Poppins 600/700/800 + Inter 400/500/600 woff2
restaurant_pos/public/js/rpos-fx.js         optional effects layer (≤150 lines)
```

* **Overlay, not rewrite.** `rpos.css` stays untouched and the theme files load after it. Rollback is one line: take them out of the load list.
* **Biggest lever:** first remap the existing `--rp-*` tokens (e.g. `--rp-brand → --red-600`, `--rp-bg → #fff`, `--rp-sunk → --cream-100`). That re-skins about 70% of the UI with no selector work. Then override the 219 hard-coded hexes selector by selector.
* **Loading:** append the 6 CSS files + `rpos-fx.js` to the `frappe.require([...])` asset list in `rpos.js:20`, and to the print-window `<link>` in `rpos_back.js:1584` so printed reports match. This edits an asset list only, with no logic change. Using `hooks.py → app_include_css` instead would load the theme on every Desk page, which the prompt forbids.
* **Scope:** `.rpos` (the existing root). Frappe overrides use `body[data-route="rpos"]`.
* **Dark mode:** `.rpos[data-theme="dark"]`. Nothing sets this yet: no element can be added, so there's no toggle. It can follow `prefers-color-scheme` or be set from the console/localStorage until a toggle is approved. **Decision needed (D5).**

---

## 3. Selectors to theme (by file)

**tokens.css:** `.rpos` (all `--rp-*` remapped + new `--red-*`, `--amber-*`, `--cream-*`, `--esp-*`, role, radius, shadow, motion tokens), `.rpos[data-theme="dark"]`.

**base.css:** `.rpos` (font, canvas, color), `.rpos ::selection`, `.rpos *::-webkit-scrollbar*` / `scrollbar-color`, `.rpos :focus-visible`, `.rpos input/select/textarea` (`accent-color`), `.rpos .ar` (stays IBM Plex Sans Arabic), `.rp-num`, `.rp-clock`, `.rp-tbl .r`, `.rp-line .amt`.

**surfaces.css:** `.rp-side`, `.rp-brand`, `.rp-logo`, `.rp-nav-g`, `.rp-side-me`, `.rp-head`, `.rp-pageic`, `.rp-qsearch`, `.rp-today`, `.rp-prayer`, `.rp-card`, `.rp-card-h`, `.rp-kpi`, `.rp-kstrip`, `.rp-tcard`, `.rp-plan`, `.rp-item`, `.rp-cart`, `.rp-cart-h`, `.rp-cart-f`, `.rp-kot`, `.rp-ucard`, `.rp-rail`, `.rp-rsearch`, `.rp-msplit`/masters sub-sidebar, `.rp-setwrap`, `.rp-modal*`, `.rp-drawer`, `.rp-log`, `.rp-empty`, `.rp-tbl th/td`.

**components.css:** `.rp-btn` (+ `.primary .gold .green .danger .solid .ghost .sm .big .icon .on [disabled]`), `.rp-seg`, `.rp-perseg`, `.rp-pills/.rp-pill`, `.rp-input` + modal inputs, `.rp-searchbox`, `.rp-check`, `.rp-badge.*`, `.rp-hpill.*`, `.rp-nav` (+ `.on`, `.rp-dotn`), `.rp-qty`, `.rp-opt`, `.rp-type`, `.rp-steps`, `.rp-total`, `.rp-sum`, `.rp-balance`, `.rp-x`, `.rp-toast`, `.rp-legend`, `.rp-pt.*` and `.rp-tcard.*` states, `.rp-kot.*` states, `.rp-item .sig/.qtyb/.pr`, `.rp-dot` (veg/non-veg/egg colours kept), `.rp-hbar`, `.rp-vbar`, `.rp-fbar`, `.rp-chart .area/.ac/.fc/.lw/.now`, report heat cells, `.rp-ritem`, `.rp-rgrp`, `.rp-railgrip`, `.rp-chlogo` (delivery-app brand colours kept), Moyasar and reservation blocks.

**motion.css:** hover/press system on `.rp-item`, `.rp-pill`, `.rp-kot`, `.rp-tcard`, `.rp-line`, `.rp-list-row`, `.rp-ritem`; `.rp-btn.primary` shine; `.rp-nav.on` bar; `.rp-seg` thumb; `.rp-modal` rise; `.rp-toast`; `.rp-pt.late` / `.rp-kot.late` status pulse (no shaking). Existing keyframes `rp-pulse`, `rp-fade`, `rp-glow`, `rp-sheet`, `rp-wait`, `rp-spin` get retuned to the new easing. A global reduced-motion block.

**Phone layout** (`.rpos.rp-phone …`, lines 1008–1233): every rule above also has to work there, with press states and no hover.

---

## 4. Classes / attributes I will add

**Only `rpos-fx.js` adds anything**, and only to existing elements:
| Added | On | Purpose |
|---|---|---|
| `style="--i:N"` (N ≤ 12) | `.rp-items > .rp-item`, `.rp-kds > .rp-kot`, `.rp-tgrid > .rp-tcard` | stagger entrance |
| `style="--mx;--my"` | `.rp-item`, `.rp-pill` while hovered (desktop only) | cursor glow |
| `.fx-bump` (removed after animation) | `.qtyb`, `.rp-dotn` when their number changes | badge bump |
| `.fx-pop` (removed after animation) | `.rp-total b` when its value changes | total pop |
| `.fx-added` (removed after 500 ms) | the `.rp-item` that was tapped | red ring pulse |
| `.fx-ghost` (a detached decorative clone, `aria-hidden`, `pointer-events:none`, removed after 500 ms) | appended to `body` | fly-to-cart |
| `data-fx="on"` | `.rpos` | lets CSS know the script loaded |

The script only observes DOM mutations and clicks; it never cancels or reads events for logic. If it fails, nothing changes except that the decoration is missing.

---

## 5. Frappe defaults that appear on POS routes, and how they're overridden

| Default | Where it appears | Override (scoped to `body[data-route="rpos"]`) |
|---|---|---|
| **Freeze overlay** `.freeze-message-container` / `#freeze` | **Every API call**: `this.call()` defaults to `freeze = true` (`rpos.js:236`), plus 6 explicit freezes | warm espresso backdrop + blur, cream spinner card |
| `frappe.msgprint` modal `.modal.msgprint-dialog` | 6 calls | white, `radius-xl`, `shadow-3`, cream header, red primary |
| `frappe.confirm` modal | 2 calls | same as above, Yes = red primary, No = secondary |
| `.modal-backdrop` | with the two above | `rgba(36,24,21,.45)` + `blur(6px)` |
| Frappe's own `.btn-primary`, `.btn-default` inside those modals | same | mapped to `.rp-btn` look |
| Error/server message (`frappe.msgprint` from `frappe.throw` on the server) | any failed call | same dialog skin |
| Native scrollbars, `::selection`, `accent-color` | everywhere | base.css |

Not used on the POS (so no override needed): `frappe.show_alert`, `frappe.ui.Dialog`, `frappe.prompt`, awesomplete.

---

## 6. Font choice

**Headings, nav, buttons, prices, totals → Poppins 600/700/800. Body, forms, tables → Inter 400/500/600. All numbers → Inter with `tabular-nums`.**

Why Inter for body: RPOS is dense. It has data tables, report rails, KPI strips, settings forms and 13px meta text. Poppins is about 8–10% wider at the same size and has no tabular figures, so as body text it would truncate labels that already use `text-overflow: ellipsis` (KPI tiles, sidebar, report list) and break the "nothing reflows" rule. Inter is already what's used, so body metrics stay the same. Arabic stays on IBM Plex Sans Arabic, because Poppins has no Arabic glyphs.

**Reflow risk with Poppins headings:** Poppins is wider, so nowrap headings and buttons could clip. I'll apply it to page titles, card headers, buttons and totals, then check each at 1024 / 1366 / 1920 with the 50% overlay in Step 2. Where it clips, it falls back to Inter 700.

Fonts will be **self-hosted woff2** in `public/fonts/` (the Google Fonts `@import` in `rpos.css` stays for the old theme and is overridden). This also helps terminals with poor internet.

---

## 7. Decisions needed before Step 2

* **D1. Table and ticket status colours.** Today **Occupied = red**. The prompt allows red only for "Delayed". Proposal:

  | State | Today | Proposed |
  |---|---|---|
  | Free | green | green (Ready palette) |
  | Occupied | **red** | **blue** (New palette) |
  | Billed | amber | amber (Cooking palette) |
  | Reserved | navy | violet (Served palette) |
  | Cleaning | grey | warm espresso-grey |
  | Late table / late KOT | red pulse | red, breathing border (Delayed) |
  | KOT New / Preparing / Ready | navy / amber / green | blue / amber + pulsing dot / green |

  Staff learned "red = occupied", so this changes what they read at a glance. Alternatively, keep Occupied red as an exception.
* **D2. Chart and placeholder colours in JS.** `RP_COLORS` (`rpos.js:36`) starts with the old green and colours item placeholders and chart series. Changing that one constant is a visual-only edit but touches JS. Allow it, or leave it?
* **D3. Count-up on the total.** A cashier glancing during the 300 ms animation would read a wrong number. I recommend **pop only, no count-up**.
* **D4. Asset-list edit** in `rpos.js:20` and `rpos_back.js:1584` (needed to load the theme on the POS page only). OK?
* **D5. Dark mode trigger:** follow the OS setting, or ship it dormant until a toggle is approved?

---

## 8. Confirmation of hard limits

* No change to features, business logic, API calls, DocTypes, permissions, data flow or `frappe/`/`erpnext/` core.
* No change to `display`, `position`, `width`, `height`, `grid-template-*`, `flex-direction`, `order` or element order. `rpos.css` itself is not edited.
* JS changes are limited to the asset-list lines in D4 (+ D2 if approved) and the new isolated `rpos-fx.js`.
* `transform` only inside transitions and animations.

---

## 7a. Decisions (approved 2026-12-17: "go with your recommendations")

* D1: Occupied tables blue. Applied to the real v3 states: Available green · Seated light blue · Dining solid blue · Billed amber-brown · Reserved violet · Cleaning espresso stripes · late red outline. Kitchen tickets: New blue · Preparing amber · Ready green · late red.
* D2: palette constants changed (colour literals only): `RP_COLORS` (rpos.js), plus the same kind of chart/legend colour lists in `rpos_back.js` (`RP_PALETTE`, chart default, scatter tones and shading) and `rpos_ops.js` (`pay_cols`, channel bars, sales-chart legend). Delivery-app brand marks and the colour-picker defaults (saved data) are untouched.
* D3: total gets a pop only, no count-up (Step 4).
* D4: theme loaded from `rpos.js` (asset list) and the report print window.
* D5: dark mode ships dormant (`.rpos[data-theme="dark"]` tokens exist; nothing sets it yet).

## 7b. Step 2 result (tokens + base + surfaces, plus the colour pass on components)

Files: `public/css/rpos-theme/{tokens,base,surfaces,components}.css`, `public/fonts/` (Poppins 600/700/800, Inter variable, OFL licences). `rpos.css` is not edited.

Layout check, done by measuring every element's box before and after (local pages built from the app's own markup, 5 screens × 1366 and phone): **no element moves vertically or changes height on any screen.** What does change width, by design:
* buttons, pills and sidebar items are Poppins 600 at 1px smaller with −0.03em tracking, measured on 30 labels at 92–93% of the old width (never wider), line boxes pinned to the old height;
* headings are Poppins at their old size, so a title can read 1–5px wider inside its own box;
* prices use tabular figures (+2px on "SAR 42.00").

Deviations from the master prompt, each for "no layout change":
* scrollbars keep the platform width (8px would widen every panel by 7px on Windows); only colour changes;
* wrapping text (dashboard headline, item names) stays in Inter at its size, because Poppins moves line breaks;
* the signature heading stroke is painted inside the header's bottom padding (a pseudo-element would need `position` on the heading);
* the inset food photo is a `clip-path`, not padding.

Design calls made in Step 2 (easy to reverse):
* amber and green buttons (Pay, Accept, Approve, Charge, Capture, Receive) are red primaries; destructive buttons (Reject, Remove) are white with red text so they never look like Accept;
* kitchen ticket buttons are secondary (soft red); only a **late** ticket's button is solid red;
* charts use espresso bars with amber for "today", never red;
* status badges get a 1px inset ring so they stay visible on cream.

Before/after images: `docs/theme/screens/step2-harness/`.

## 9. Screenshots: blocked

Playwright (Python 1.58) and its Chromium are installed and ready. No local site is running (`localhost:8000` is down). The staging site `https://test2.itfarmer.in` is up but needs a login. To capture the 12 screens (+ order screen with items in the cart, kitchen with tickets, a modal, phone layout) at **1366×768, 1920×1080 and 1024×768**, I need a login on staging that can see every screen (an Admin RPOS user). Screenshots will go in `docs/theme/screens/before/` and are only taken, never acted on.

## 7c. Step 3 — components, all states (awaiting approval)

**Preview route:** `/rpos-theme-preview` (login required; guests are sent to the login page). Add `?lang=ar` for Arabic/RTL. It is not in the sitemap and nothing links to it. It shows every control in rest / hover / pressed / focus / disabled / selected, in a light panel and a dark panel. Hover, pressed and focus are forced copies of the real `:hover` / `:active` / `:focus-visible` rules, generated when the page is requested and placed right after the originals, so the cascade matches the app. No generated files are committed.

**What changed**
- State matrix in `components.css`: pressed colours for every control; one keyboard focus ring everywhere (red; amber on red fills; drawn inside scrolling rows and the qty stepper so it is not clipped); one disabled look; custom checkbox only inside `.rp-check`, which already sizes it at 18px; input hover.
- New semantic tokens `--state-hover/press/strong/stronger/disabled/disabled-strong`, `--track`, `--rule-soft`, `--surface-red-press`, remapped in dark mode. Control states no longer use raw cream values, so they work on dark.
- `--tbl-busy` / `--tbl-billed`: solid table fills that stay the same in dark mode (the `-fg` status tokens turn light there).
- Screens from the Saudi work: language switch, booking-table pick, platform intro and warning, date field, empty state, ZATCA steps and alert, and cash count. The theme now outranks the `<style>` that `rpos_ksa.js` and `rpos_cash.js` inject.
- RTL: every physical `border-left/right` in the theme is now logical. The heading stroke and the slide-in shadows get `[dir="rtl"]` versions. In Arabic, all three font tokens use the app's Arabic stack, because Poppins has no Arabic and rpos.css's `letter-spacing: 0 !important` would cancel the width-parity spacing.

**Verified:** 5 screens × (1366, phone). 0 elements move vertically and 0 change height. The remaining changes are in-box width changes already listed in Step 2. ruff 0.14.10, compileall and `node --check` all pass.

**Left for Step 5:** dark surfaces (quick search, sidebar and cart backgrounds still use light cream). Dark mode stays switched off.

## 7d. Step 4 — motion, card hover system, rpos-fx.js (awaiting approval)

**New files:** `public/css/rpos-theme/motion.css` (loaded last) and `public/js/rpos-fx.js` (147 lines, no dependencies). `rpos.js` changes only its asset list (adds both files).

**Motion:**
- One transition set for all controls, with a spring on transforms.
- Press feedback for every pointer: scale .97 on buttons, pills and tiles, .92 on icon buttons, .9 on the qty stepper, .98 on cards.
- Hover runs only under `(hover: hover) and (pointer: fine)`:
  - Primary CTA: lifts 1px, a shine sweeps across it, and the send/chevron icon slides 4px (mirrored in RTL).
  - Food card: lifts with a warm shadow and a red border, a red→amber line draws along the bottom, the Signature badge wiggles, the price turns red, and the photo zooms inside its own frame (`object-view-box`, where supported).
  - Table cards: lift and the same bottom line. Menu tiles and KDS tickets: lift.
- Entrances: staggered fade-rise, at most 12 steps of 35ms. They run only after a user changes screen, category, floor, station or view; polls and add-to-cart re-renders never replay them.
- Dialogs rise in; the phone keeps its bottom sheet. The toast rises in.
- Add to cart: a ring on the card, the photo flies to the total (or to the phone cart bar), the count bumps, and the total counts up and pops.
- A late KDS ticket "breathes" red, using `filter`.
- Reduced motion turns all of this off.

**rpos-fx.js** sets only `data-fx-in`, `data-fx-hold`, `--i` and the classes `fx-added`, `fx-bump` and `fx-pop`. It creates one aria-hidden, click-through ghost image that removes itself. During the count-up it writes in-between numbers; the final text is always exactly what RPOS rendered. The count-up runs only for the plain `1,234.00` number format, and only when the same order's total changes. It reads no data and calls nothing in RPOS.

**Deviations from the master prompt:**
- Food card lifts 4px, not 6px. `.rp-items` has 4px of top padding, so more would clip the first row.
- No lift on category pills or floor tabs. They sit in a sideways-scrolling row with 2px padding, so a lift would be clipped. They get colour and press feedback only.
- Late tables keep rpos.css' still red outline: the Saudi work removed their pulse on purpose.
- Not built, because RPOS has nothing to attach them to: wishlist heart, segmented sliding thumb (it would need an extra element), the warm sheen over photos (the first thing the performance budget says to drop), cursor glow, and route-change View Transitions.

**Verified (harness):** the same 5 screens × 2 widths as Step 3 give the same counts, with 0 vertical moves or height changes. A simulated rpos.js (one that rebuilds the grid on each tap) confirms ring, bump, one ghost that is removed, an exact final total, no entrance on add, and nothing at all under reduced motion. A 28s recording was made.

## 7e. Step 5: dark mode, Frappe overrides, reduced motion, performance, contrast

**Dark mode** is still dormant (D5): nothing sets `data-theme="dark"`. It is now complete, so it can be switched on whenever a toggle is approved.
- The last 62 raw light values in `surfaces.css` / `components.css` now use role tokens. Each light value is exactly the one it replaced, so light mode is unchanged.
- New role tokens, remapped in dark: `--rule-faint`, `--surface-amber`, `--border-red-soft`, `--icon-strong`, `--decor-zone`, `--decor-wall`.
- Checked on all 5 screens in dark mode, including the payment dialog.

**Frappe overrides** (`frappe-overrides.css`, scoped to `body[data-route="rpos"]`, so the rest of the Desk is untouched):
- The freeze overlay (shown on every API call) gets a cream wash, with no blur because it flashes on each call.
- `msgprint` / `confirm` dialogs get a 24px radius, the large shadow, cream header and footer, a Poppins title, a red primary button and a white secondary button.
- Backdrop: espresso scrim with a 6px blur.
- The dialog rises 12px instead of Frappe's 50px slide.
- The tokens are declared for these elements too, because they live outside `.rpos`. Inside them this also overrides Frappe's own `--red-*`, `--amber-*` and `--success` names, so Frappe's reds become the brand reds there.
- `!important` is used twice, only where Frappe itself uses `!important`: the pressed primary button and the button focus ring.
- Tested against the live site's own `desk.bundle.css`. On another route, Frappe's dialog is unchanged.

**Contrast (WCAG AA):**
- All text pairs pass in light and dark: text, secondary and muted text on every surface, red text, the status chips, the table fills, and Signature.
- Two fixes:
  - `--grad-red` is now red-600 → red-700. With red-500 at the top, white labels were 4.0:1; now they are 4.8:1.
  - Dark `--action` is red-600, not the prompt's red-500, for the same reason.
  - The "new" tag in the reports list uses the status brown: 6.3:1 instead of 3.96:1.

**Reduced motion:** `motion.css` (everything under `.rpos`), `frappe-overrides.css` (dialogs) and `rpos-fx.js` (no fly-to-cart, count-up or entrances). Loading spinners stand still under reduced motion.

**Performance** (108 food cards, CPU throttled 4×, 3 runs each; "jank" is the total time frames ran over 16.7ms):

| | hover sweep | 4 add-to-cart taps |
|---|---|---|
| no motion layer | 72ms | 1344ms (the grid rebuild alone) |
| Step 4 as shipped | 287ms | 2409ms |
| after this pass | 314ms | 1670ms |

- The cost on taps came from the "hold" attribute on the whole grid, which restyled every card twice per tap. It is replaced by a class on the one new card under the finger.
- `will-change` is no longer added on hover.
- No other piece moved the numbers beyond the run-to-run noise: photo zoom, shadow transition, bottom line, ring, fly-to-cart, count-up and observer were each tested.
- Hover still costs about 240ms of jank over a 2-second sweep across 108 cards on a 4× slowed CPU. If a real terminal struggles, the next things to drop are the card shadow transition and the photo zoom.

**Verified:** the same 5 screens × 2 widths give the same counts, with 0 vertical moves or height changes. The fx behaviour tests pass in normal and reduced motion. ruff 0.14.10, compileall and `node --check` pass. `rpos-fx.js` is 149 lines.

## 8. Self-review gate (master prompt §10)

These scores come from scanning the computed styles of every element on the 5 harness screens (1366 wide), plus the measurements in §7e.

| # | Check | Score | Evidence / what was fixed |
|---|---|:-:|---|
| 1 | Layout identical (50% overlay) | 2 | 0 vertical moves or height changes on 5 screens × 2 widths; the overlay shows every box in place. Only text widths inside their own boxes differ (Poppins / tabular digits). |
| 2 | Red only for actions, selection, cart, totals; amber under 5%, never small text | 2 | Red text appears only on actions, selected tiles, totals and late/danger states (late, sold out, allergy notes, negative KPI deltas). Amber covers 0–0.8% of each screen, with 0 amber small text. Red icons appear only on actions and selected tiles. |
| 3 | Warm neutrals, no cold grey | 2 | No cold grey neutral. The only blue/green/violet tints are the status palette (New, Ready, Reserved). 0 pure black. |
| 4 | Hover (desktop) and press (touch) on every card type | 2 | Fixed in this pass: floor-plan tables (press, outside edit mode only), waiting-list rows, user cards, phone cart bar, prayer-bar button, scroll arrows. Pills and floor tabs have hover colour and press, but no lift (clipped row). |
| 5 | transform/opacity only, 60fps, reduced motion | 1 | Only transform, opacity, filter, background-position, and box-shadow on hover are animated. Reduced motion turns everything off. Not a solid 60fps: with 108 cards on a 4× slowed CPU, a hover sweep adds about 240ms of jank over 2s (§7e). Next to drop if a terminal struggles: the card shadow transition, then the photo zoom. |
| 6 | All numbers tabular | 1 | Added in this pass: KPI deltas, occupancy %, payment tile amount. Left proportional on purpose: the header prayer time (tabular widened it and moved the header items next to it), table-plan guest/minute labels (they would ellipsize on small round tables), and waiting-list minutes (they moved the badge). The no-movement rule wins over this one. Digits inside sentences stay proportional. |
| 7 | AA contrast, light and dark | 2 | Every text pair passes (§7e). Red on cream is 6.2:1, cook-brown on amber 6.3:1, white on red 4.8:1 or better. |
| 8 | No Frappe defaults on POS routes | 2 | Freeze, msgprint, confirm and backdrop are themed (§7e). `show_alert`, `ui.Dialog`, `prompt` and awesomplete are not used by the POS. Checked against the live `desk.bundle.css`, not yet in the live app. |
| 9 | Nothing from §8 | 2 | Fixed in this pass: the last `#fff` and white overlays in theme CSS are now tokens (`--text-on-red`, new `--white-rgb`), and the last off-scale radii moved onto 5/8/12/18/24 (food marks, booth tables and circles kept on purpose). No emoji icons, no glass on cards, no shadow heavier than shadow-3. `!important` is used only against Frappe's own `!important` and in the reduced-motion block the prompt prescribes. |
| 10 | Same bar as the reference fast-food look | 1 | Strong: red CTAs, cream panels, Poppins headings, food cards with inset photos, warm data colours. Weaker: RPOS has no hero, promo or banner areas, which carry much of that look in the reference; the status palette brings in blue and violet; photo quality depends on each outlet's menu images; nothing has been seen on a real terminal yet. Those are content and testing gaps, not CSS ones. |

## 9. Follow-up after the live review (sidebar edge, chart colours)

- **Sidebar edge:** the sidebar and the reports/menu rails now draw their right edge (left in Arabic) in `--border-strong`. The sidebar's was transparent, and the rails' cream line barely showed against the cream canvas. Colour only; the 1px border was already there.
- **Charts:** a categorical order, `--series-1…7` (blue, orange, aqua, yellow, magenta, green, violet), defined light and dark in `tokens.css`. It was checked with the dataviz validator, and every hard check passes in both modes:
  - Light: worst adjacent colour-blind ΔE 11.8, worst normal-vision ΔE 20.5.
  - Dark: worst adjacent colour-blind ΔE 10.1, every slot at least 3:1 against the dark surface.
  - Red stays out of charts, because it means action and lateness. Espresso was rejected because it reads as grey.
  - In light mode, orange, aqua, yellow and magenta are under 3:1 against white. Every multi-series chart keeps its legend and labels (the relief rule).
- **Where the colours go:**
  - Single-series bars and areas use `--data-1` (series-1 blue).
  - Weekly trend: weekdays blue, weekend aqua, today orange.
  - Channel bars and payment mix take the series order.
- **Server colours:** report series coloured by the server with the previous theme's hexes are remapped in `rpos_back.js` (`RP_RECOLOR`), each to its own slot, so no two series in a chart match. No Python changed.
