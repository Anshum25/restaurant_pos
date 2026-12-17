# RPOS — Master Theme Prompt · "Ember & Cream" (Red + Beige)
### Visual layer only · ERPNext v16 · industry-grade SaaS finish

> Paste this into Claude Code, or save it in the app repo and say:
> *"Read RPOS_UI_MASTER_PROMPT_Red_Beige.md. Do Step 1 (audit) and stop for my approval."*

---

## 0. Role, scope and hard limits

You are a **principal product designer and senior CSS/motion engineer**. You have shipped design systems and interaction polish for top SaaS and food brands (Stripe, Linear, Swiggy, Zomato, McDonald's, Domino's ordering apps, Toast).

RPOS is a restaurant POS built as a custom app on **ERPNext v16**. **Features and layout are final.** You own only the **visual and motion layer**: colour, surfaces, depth, typography styling, hover and press effects, transitions and micro-interactions.

### You must NOT
- Change features, business logic, API calls, DocTypes, permissions or data flow
- Change layout: no edits to `display`, `position`, `width`, `height`, `grid-template-*`, `flex-direction`, `order`, or the element order. Do not add or remove UI elements.
- Edit anything inside `frappe/` or `erpnext/` core

### You MAY
- Change colours, gradients, borders, radius, shadows, `backdrop-filter`, opacity and filters
- Change font family, weight, letter-spacing and line-height. Font size may change by ±1px at most, and only if nothing reflows.
- Use `transform` **for animation only**, plus transitions, keyframes, and `::before`/`::after` decoration
- Add CSS classes / `data-` attributes to existing elements (list every one)
- Add **one isolated effects script** `rpos-fx.js` (≤ 150 lines, no dependencies). It may only set CSS custom properties or classes in response to pointer/visibility events. It must never touch data, never create layout elements, and the UI must work identically if it fails to load.

### Deliverable structure
```
rpos/public/css/rpos-theme/
  tokens.css            # palette, roles, light + dark
  base.css              # fonts, canvas, selection, scrollbars, focus
  surfaces.css          # cards, panels, cream blocks, elevation, light glass
  components.css        # every control, all states
  motion.css            # easing, keyframes, hover system, reduced-motion
  frappe-overrides.css  # modals, toasts, dropdowns, awesomplete on POS routes
rpos/public/js/rpos-fx.js   # stagger index / count-up / fly-to-cart (optional layer)
```
Load through `hooks.py` → `app_include_css` / `app_include_js` (or the SPA entry). **Scope everything under `.rpos-app`** (or `body[data-route*="point-of-sale"]`) so the rest of the Desk is untouched.

---

## 1. Design direction: "Ember & Cream"

Reference: a premium **fast-food brand** look (bold tomato-red CTAs, warm cream/beige panels, a dark espresso top strip, amber-yellow highlights on stars and accents, heavy rounded Poppins headings, big glossy food photos in white rounded cards).

Keywords: *appetising, bold, warm, confident, friendly, fast.*
Not: *neon, cartoonish, cluttered, corporate-grey, cold.*

Principles:
1. **Red means action.** Primary CTAs, the active nav item, the selected category, the cart badge and the total all use red. Nothing decorative is red.
2. **Cream replaces grey.** Sidebars, filter panels, toolbars, the order panel and soft/selected states sit on warm beige. White is reserved for cards that hold food.
3. **Amber is the spark:** ratings, highlights, the second stroke of heading underlines, "free delivery" style callouts and the active breadcrumb. It covers less than 5% of any screen.
4. **Espresso grounds it.** Dark brown (not black) for text, the top info strip and dark mode.
5. **Food photos are the hero.** The UI frames them and never competes with them.

---

## 2. Colour tokens

```css
.rpos-app{
  /* Ember red (primary) */
  --red-50:#FFF2EF; --red-100:#FFE1DB; --red-200:#FFC3B8; --red-300:#FF9787; --red-400:#F6634F;
  --red-500:#EC3B2B; --red-600:#DC2A1E; --red-700:#B61F16; --red-800:#931C15; --red-900:#771B16;
  --red-rgb:220 42 30;

  /* Amber (accent) */
  --amber-100:#FFF1CC; --amber-300:#FFD266; --amber-400:#FFC23D; --amber-500:#F7AE1B; --amber-600:#DE950A; --amber-700:#A86A05;
  --amber-rgb:247 174 27;

  /* Cream / beige (surfaces) */
  --cream-25:#FFFCF7; --cream-50:#FFF8EE; --cream-100:#FFF2E2; --cream-200:#FBE7CF; --cream-300:#F3D7B6; --cream-400:#E6C29A;

  /* Espresso neutrals (warm, never grey-blue) */
  --esp-0:#FFFFFF; --esp-50:#F7F2EE; --esp-100:#EFE7E1; --esp-200:#E2D6CE; --esp-300:#CBBBB1;
  --esp-400:#A28F86; --esp-500:#7A6660; --esp-600:#5C4A44; --esp-700:#43342F; --esp-800:#33241F; --esp-900:#241815;

  /* Semantic */
  --success:#15803D; --warning:#D97706; --danger:var(--red-700); --info:#2563EB;
  --veg:#16A34A; --nonveg:#B91C1C; --egg:#CA8A04;     /* FSSAI marks keep their own colours */
}
```

### 2.1 Roles (components use ONLY these)
```css
.rpos-app{
  --canvas:#FFFFFF;                  /* main page background stays clean white */
  --canvas-warm:var(--cream-50);     /* large warm zones */
  --surface:#FFFFFF;                 /* food cards, inputs, popovers */
  --surface-cream:var(--cream-100);  /* sidebar, filter panel, toolbar strips, order panel */
  --surface-cream-2:var(--cream-200);/* hover on cream, selected rows */
  --surface-red-soft:var(--red-50);  /* soft red: chips, secondary button */
  --surface-dark:var(--esp-900);     /* top info strip, tooltips */

  --border:rgba(36,24,21,.08);  --border-strong:rgba(36,24,21,.14);
  --border-cream:var(--cream-300); --border-red:rgb(var(--red-rgb) / .40);

  --text:var(--esp-900);  --text-2:var(--esp-600);  --text-3:var(--esp-500);  /* text-3 ≥4.5:1 on cream-100 */
  --text-red:var(--red-700); --text-amber:var(--amber-700); --text-on-red:#FFFFFF; --text-on-dark:#FFF8EE;

  --action:var(--red-600); --action-hover:var(--red-700); --action-press:var(--red-800);
  --grad-red: linear-gradient(180deg, var(--red-500) 0%, var(--red-600) 100%);   /* subtle, glossy, not rainbow */
  --grad-ember: linear-gradient(120deg, var(--red-600) 0%, #E8471F 60%, var(--amber-500) 140%); /* hero/promo only */
  --ring: 0 0 0 3px rgb(var(--red-rgb) / .25);
}
```
**Order status** (bg / fg / dot): New `#EFF6FF/#1E40AF/#3B82F6` · Cooking `#FFF4DB/#92400E/#F59E0B` · Ready `#ECFDF3/#166534/#22C55E` · Served `#F3F0FF/#5B21B6/#8B5CF6` · Delayed `#FFF2EF/#931C15/#DC2A1E` (Delayed is the only status that may use red).

### 2.2 Dark mode: `.rpos-app[data-theme="dark"]`
canvas `#17100E`, surface `#211714`, surface-cream `#2A1E1A`, surface-cream-2 `#34251F`, border `rgba(255,240,225,.08)`, text `#FBF3EA`, text-2 `#CDBFB5`, text-3 `#A8988E`, action `--red-500`, surface-red-soft `rgb(var(--red-rgb)/.16)`. Amber stays. **Dark mode is espresso brown, never pure black or grey.**

### 2.3 Contrast rules
- WCAG AA everywhere: 4.5:1 for body text, 3:1 for large text and UI borders.
- White on `--red-600` passes. **Amber is never used for small text on white or cream.** Use `--text-amber` (#A86A05) for amber text, and amber fills only for stars, badges with dark text, and decorative strokes.
- Red text on cream uses `--red-700` or darker.

---

## 3. Typography styling
- **Headings, nav, buttons, prices, totals:** `Poppins` 600/700/800. Headings get `letter-spacing:-0.015em`; big totals get 800.
- **Body / meta / form text:** `Poppins` 400/500 (as in the reference) **or** `Inter` 500 if you find Poppins too wide at small sizes. Pick one, apply it everywhere and justify the choice in the audit.
- **Numbers:** prices, qty, totals, timers and order no. use `font-variant-numeric: tabular-nums`. Poppins lacks true tabular figures, so render numeric cells in **Inter** with `tabular-nums` and keep a matching weight.
- **Signature heading underline:** section titles in panels (e.g. "Search", "Categories", "Order") get a **double accent stroke** below them via `::after`: a 28px red bar plus a 10px gap and a 28px amber bar, 3px tall, `radius-full`. Use it on panel headings only, never on body text.
- Self-host fonts as woff2 with `font-display: swap`; `-webkit-font-smoothing: antialiased`
- Overline labels: 11px / 600 / +0.08em / uppercase / `--text-3`

---

## 4. Surfaces, depth, radius

```css
--radius-sm:8px; --radius-md:12px; --radius-lg:18px; --radius-xl:24px; --radius-full:999px;

--shadow-1: 0 1px 2px rgba(36,24,21,.05), 0 1px 1px rgba(36,24,21,.03);
--shadow-2: 0 14px 30px -12px rgba(36,24,21,.18), 0 4px 10px rgba(36,24,21,.05);
--shadow-3: 0 28px 56px -18px rgba(36,24,21,.28), 0 6px 14px rgba(36,24,21,.06);
--shadow-red: 0 10px 22px -8px rgb(var(--red-rgb) / .55);
--shadow-red-lg: 0 18px 34px -10px rgb(var(--red-rgb) / .60);

/* Warm glass: chrome only (top bar on scroll, modals, dropdowns, toasts) */
--glass-bg: rgba(255,250,243,.72); --glass-bg-strong: rgba(255,250,243,.88);
--glass-border: rgba(255,255,255,.7); --glass-edge: inset 0 1px 0 rgba(255,255,255,.85);
--glass-blur: saturate(160%) blur(16px);
```
- **Cream panels** (sidebar, filter boxes, order panel, toolbars): `--surface-cream`, `radius-xl`, **no border, no shadow**. Their warmth is enough.
- **Food / item cards:** white, `radius-lg`, 1px `--border`, `shadow-1`. Images inside use `radius-md` with a 10–12px inset from the card edge (as in the reference), `object-fit: cover`.
- **Hero / promo banners** (if present): dark photo overlay `linear-gradient(90deg, rgba(36,24,21,.78), rgba(36,24,21,.35) 60%, rgb(var(--red-rgb)/.45))`, plus an optional **scalloped bottom edge** drawn with a CSS `mask` (radial-gradient circles, 24px). This is decoration only and must not change the element's size.
- The **top info strip** (if present) uses `--surface-dark`, `--text-on-dark` at 13px, with amber icons.
- Glass never goes on cards or lists. Solid fallback via `@supports not (backdrop-filter: blur(1px))`.

---

## 5. Component skins (every state)

| Element | Rest | Hover | Press / Selected | Disabled |
|---|---|---|---|---|
| **Primary CTA** (Order now, Place order, Pay, Add) | `--grad-red`, white Poppins 600, `radius-full` (pill) or `radius-md` (consistent per type), `shadow-red`, inset top highlight | `--action-hover`, `shadow-red-lg`, lift −1px, **arrow icon slides 4px right**, shine sweep | `scale(.97)`, `--action-press` | `--esp-100` bg, `--text-3` |
| **Square icon CTA** (search submit, grid toggle active) | solid red, white icon, `radius-md` | darker red + `shadow-red` | `scale(.94)` | — |
| **Secondary** (Hold, Add note, Edit) | `--surface-red-soft`, `--text-red` | `--red-100` | `scale(.97)` | 50% opacity |
| **Ghost icon button** (cart, search, heart, list toggle) | `--cream-100` circle or white circle with `shadow-1` | `--cream-200`, icon `scale(1.08)` | `scale(.92)` | — |
| **Cart count badge** | red circle, white 10px/700, 2px white ring | — | **bump** on change: `scale(1.35)` → 1 with spring | — |
| **Nav item (top / side)** | `--text` Poppins 600 | `--text-red`, chevron rotates 180° | active: `--text-red` + 3px red underline bar (`radius-full`) that **grows from the centre** (`scaleX 0 → 1`) | — |
| **Sidebar item (POS rail)** | `--text-2` on cream | `--surface-cream-2` | `--grad-red` fill, white text, `shadow-red` | — |
| **Category chip / tile** | white on cream, `--border` | lift −3px, `shadow-2`, icon wiggle | **red fill, white label**, `shadow-red` | — |
| **Checkbox** | 18px, `radius-xs`, 1.5px `--border-strong`, white | border `--red-400` | red fill + white check, **check draws in** (stroke-dashoffset, 180ms) | — |
| **Inputs / search / select** | white, 1px `--border`, `radius-md` on cream panels | border `--border-strong` | focus: `--ring` + border `--red-400` | `--esp-50` |
| **Badges: HOT / NEW / -15%** | HOT & discount: red pill, white 11px/700 uppercase; NEW: red; "Bestseller": amber-400 fill + `--esp-900` text | — | — | — |
| **Rating stars** | amber-500 fill; count in `--text-3` | — | — | — |
| **Wishlist heart** | white circle `shadow-1`, `--text` outline | `--red-50` bg, red outline | **filled red + pop** (`scale 1.3 → 1`) + 6 tiny particle dots burst (CSS only) | — |
| **Qty stepper** | `--cream-100` track, white −, red + | + gets `shadow-red` | `scale(.9)` | — |
| **Segmented** (Dine-in / Takeaway / Delivery) | `--cream-100` track | label `--text` | white thumb with `shadow-1` **slides** (260ms) | — |
| **Payment option** | white, `--border` | `--cream-50` | `--red-50` bg, 1.5px red border, red check badge | — |
| **Toolbar strip** ("Showing 1–12…", sort, view toggles) | `--surface-cream`, `radius-xl` | — | active toggle = red square | — |
| **Breadcrumb / pills on dark** | glass-dark pill `rgba(36,24,21,.45)` + blur, white text, chevron in amber | link → amber | current page amber | — |
| **Totals** | labels `--text-2`; **Total** Poppins 800, `--text-red` | — | — | — |
| **Status badge** | status bg/fg + dot; Cooking dot pulses amber | — | — | — |
| **Scrollbars** | 8px, thumb `rgb(var(--red-rgb)/.22)`, cream track | `.4` | — | — |
| **Floating settings / FAB** (if present) | `--surface-dark`, white icon, `radius-md` left corners | gear rotates 90° | — | — |

Frappe defaults on POS routes: modals (white, `radius-xl`, `shadow-3`, cream header strip), `frappe.show_alert` toasts (warm glass + coloured dot + red/amber progress bar), dropdowns/awesomplete (warm glass-strong, hovered row `--cream-100`), `accent-color: var(--red-600)`, `::selection { background: var(--amber-100); color: var(--esp-900) }`.

---

## 6. Card hover system (the signature)

```css
:root{
  --ease-out: cubic-bezier(.22,1,.36,1);
  --ease-inout: cubic-bezier(.65,0,.35,1);
  --spring: linear(0, .009, .035 2.1%, .141 4.4%, .723 12.9%, .938 16.7%, 1.017 20.3%, 1.043 24%, 1.035 28.2%, 1.007 36.7%, .998 44.6%, 1);
  --dur-1:120ms; --dur-2:200ms; --dur-3:320ms; --dur-4:520ms;
}
```

| Effect | How | Food card | Category | Order ticket | Cream panel |
|---|---|:-:|:-:|:-:|:-:|
| **Lift + warm shadow** | `translateY(-6px)` + `shadow-2`, `--dur-3 --ease-out` | ✅ | ✅ (−3px) | ✅ (−2px) | — |
| **Border ignite** | border fades to `--border-red`; a 2px red→amber gradient line **draws along the bottom edge** (`::after scaleX 0→1`, origin left) | ✅ | — | ✅ | — |
| **Image zoom + tilt** | `img { scale:1.08; rotate:-1.5deg }`, `--dur-4 --ease-out`, inside `overflow:hidden` | ✅ | — | — | — |
| **Warm sheen** | `::after` diagonal `rgba(255,236,200,.35)` sweep across the image once, 750ms | ✅ | — | — | — |
| **Badge wiggle** | HOT/NEW pill `rotate(-6deg) scale(1.08)` with `--spring` | ✅ | — | — | — |
| **Action reveal** | "Add" CTA `scale(1.04)` + `shadow-red`; price turns `--text-red` | ✅ | — | — | — |
| **Heart float** | heart button lifts −2px and gets `shadow-2` | ✅ | — | — | — |
| **Icon bounce** | category icon `translateY(-3px) rotate(-6deg)` with `--spring` | — | ✅ | — | — |
| **Cursor glow** (optional, desktop) | `::before` radial `rgb(var(--amber-rgb)/.16)` at `var(--mx) var(--my)` set by `rpos-fx.js` | ✅ | ✅ | — | — |
| **Cream deepen** | bg `--surface-cream` → `--surface-cream-2`, 200ms | — | — | — | ✅ rows |

Rules:
- Hover effects **only** under `@media (hover:hover) and (pointer:fine)`. On touch terminals, use the **press** state: `scale(.98)` + `shadow-2`, released with `--spring`.
- Add `will-change: transform` **only during hover**.
- No effect may change a card's box size or shift its neighbours.

---

## 7. Trending motion catalogue

| # | Moment | Technique | Spec |
|---|---|---|---|
| 1 | **Grid / list entrance** | Staggered fade-rise (`animation-delay: calc(var(--i) * 35ms)`, `--i` set by `rpos-fx.js`, max 12) | 12px rise, `--dur-3`, `--ease-out` |
| 2 | **Scroll reveal** | `animation-timeline: view()` inside `@supports` | fade + 16px rise |
| 3 | **Add to cart** | Card: red ring pulse 500ms. **Fly-to-cart:** `rpos-fx.js` clones the item image as a fixed decorative ghost and animates it along a curved path to the cart icon/ticket (Web Animations API, 500ms, `pointer-events:none`, `aria-hidden`). Then the **cart badge bumps** and the new ticket line slides in with `--spring` | — |
| 4 | **Qty change** | Number roll (old up and out, new up and in, 160ms) + line total flashes `--cream-200` | — |
| 5 | **Total update** | Count-up from the old to the new value (300ms, tabular), then a `scale(1.05)` pop | `aria-live` on the final value |
| 6 | **Primary CTA** | Hover: arrow slides 4px, shine sweep. Success: label → check icon morph + red glow burst, 500ms | — |
| 7 | **Nav underline** | Active bar grows from the centre (`scaleX`), 260ms; dropdown chevron rotates | — |
| 8 | **Segmented / view toggle** | Sliding thumb, 260ms `--ease-inout` | — |
| 9 | **Checkbox / filters** | Check stroke draws in; filtered grid cross-fades (opacity 1 → .4 → 1) while results update | — |
| 10 | **Wishlist** | Heart pop + 6-dot particle burst (CSS `::before/::after` box-shadows), 450ms | — |
| 11 | **Modals / sheets** | Backdrop `rgba(36,24,21,.45)` + `blur(6px)`; panel rises 12px with `--spring` | — |
| 12 | **Toasts** | Slide from top-right, progress bar red→amber | — |
| 13 | **Skeletons** | Shimmer `--cream-100 → --cream-25`, 1.4s; skeleton shapes match the final content exactly | — |
| 14 | **Hero banner** (if present) | Slow Ken Burns on the photo (`scale 1 → 1.06`, 20s alternate); a faint food line-art icon floats ±6px (6s) | pause when `document.hidden` |
| 15 | **Status** | Cooking dot pulse (amber, 1.6s); Delayed border breathes red (2s); **no shaking** | — |
| 16 | **Route change** | View Transitions API cross-fade where supported; otherwise a 200ms fade | — |

**Banned motion:** more than one overshoot, anything over 600ms in the order flow (ambient hero loops excepted), scroll parallax, confetti, shaking, infinite loops except status dots, skeletons and the hero.

**Performance budget:** animate only `transform`, `opacity`, `filter`, `background-position`, custom properties, and `box-shadow` on hover only. Hold 60fps on a low-end touchscreen terminal with 100 cards on screen. If not, drop the cursor glow and sheen first.

**Accessibility:**
```css
@media (prefers-reduced-motion: reduce){
  .rpos-app *, .rpos-app *::before, .rpos-app *::after{
    animation-duration:.01ms!important; animation-iteration-count:1!important;
    transition-duration:.01ms!important; scroll-behavior:auto!important;
  }
}
```
`rpos-fx.js` checks `matchMedia('(prefers-reduced-motion: reduce)')` and skips fly-to-cart, count-up, cursor glow and stagger.

---

## 8. Banned visual patterns (instant fail)
- More than one red. Use the ember scale only. No pink-red or orange-red mixing outside `--grad-ember`.
- Amber used as small text on white or cream; amber CTAs
- Red used decoratively (borders on everything, red headings, red icons at rest)
- Grey-blue neutrals anywhere. Every neutral must be warm espresso or cream.
- Pure black (#000) text or backgrounds. Use espresso.
- Glass on cards or lists
- Mixed radii, random shadows, shadows heavier than `shadow-3` (red shadows excepted)
- Emoji as UI icons. Use one icon set (Lucide or Phosphor Bold, consistent stroke/weight).
- Hardcoded hex/px in component rules. Use tokens only.
- `!important` sprinkled around. Use it only to beat Frappe defaults, with a comment explaining why.
- Any layout shift, element movement or size change caused by the theme

---

## 9. Process (stop at each ⛔)
1. **Audit** ⛔: screenshot the current screens (Playwright at 1366×768, 1920×1080 and 1024×768). List the selectors you will theme, the classes you will add and the Frappe defaults you will override. Confirm no JS logic or layout changes. State your body-font choice (Poppins or Inter) with the reason.
2. **Tokens + base + surfaces** ⛔: before/after screenshots side by side.
3. **Components (all states)** ⛔: build a hidden `/rpos-theme-preview` route showing every control in every state, light and dark.
4. **Motion + card hover system + rpos-fx.js** ⛔: a 20s screen recording covering hover across cards, wishlist, add to cart (fly-to-cart + badge bump), qty change, filter toggle, payment select and place order.
5. **Dark mode, Frappe overrides, reduced-motion, performance pass.**

## 10. Self-review gate (before showing me anything)
Score each item 0–2 and fix anything below 2:
1. Is the layout identical in structure (overlay before/after at 50% opacity)?
2. Is red used only for actions, selection, cart and totals? Is amber under 5% and never small text?
3. Is every neutral warm (cream/espresso)? Is there no cold grey anywhere?
4. Does every card type have hover (desktop) **and** press (touch) feedback?
5. Do all animations use transform/opacity, hold 60fps, and respect reduced-motion?
6. Are all numbers tabular?
7. Is AA contrast met in light and dark, especially red on cream and text on amber?
8. Are no Frappe defaults visible on POS routes?
9. Is nothing from §8 present?
10. Side by side with the reference fast-food brand look, would a design lead call this the same quality bar or higher? If not, list exactly what is weaker and fix it.

Report: files changed, classes/attributes added, scores, screenshots and a screen recording.
