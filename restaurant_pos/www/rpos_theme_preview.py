"""Hidden theme preview: /rpos-theme-preview (add ?lang=ar for Arabic / RTL).

Every RPOS control in every state, in a light and a dark panel, for reviewing the "Ember & Cream" theme.
Login only; not in the sitemap; changes nothing.

Hover, press and focus cannot be held in a static page, so the stylesheets are copied on each request with
every :hover / :active / :focus-visible rule repeated right after itself as .pv-hover / .pv-active /
.pv-focus. Same specificity, same place in the cascade: a cell with .pv-hover looks exactly like a
hovered control in the app. Markup follows the templates in rpos.js; icons come from its RP_ICONS.
"""

import re

import frappe

no_cache = 1
sitemap = 0

THEME = ("tokens", "base", "surfaces", "components", "motion", "frappe-overrides")
STATES = (
    ("rest", "Rest"),
    ("hover", "Hover"),
    ("active", "Pressed"),
    ("focus", "Focus"),
    ("disabled", "Disabled"),
    ("on", "Selected"),
)
IMG = "/assets/restaurant_pos/images/menu/"

_icons = {}


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/rpos-theme-preview"
        raise frappe.Redirect
    context.no_cache = 1
    context.lang = (
        "ar" if (frappe.form_dict.get("lang") or "").lower() == "ar" else "en"
    )
    context.css = _stylesheets()
    context.body = _panel(dark=False, lang=context.lang) + _panel(
        dark=True, lang=context.lang
    )
    return context


# ------------------------------------------------------------------ stylesheets with forced states

_PSEUDO = (
    (":focus-visible", ".pv-focus"),
    (":focus-within", ".pv-focus"),
    (":focus", ".pv-focus"),
    (":hover", ".pv-hover"),
    (":active", ".pv-active"),
)
_RULE = re.compile(r"(?:^|(?<=[{};]))(\s*)([^{};@][^{};]*)\{([^{}]*)\}")


def _split_selectors(sel):
    parts, depth, cur = [], 0, ""
    for ch in sel:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and not depth:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return [*parts, cur]


def _forced(sel):
    out = []
    for part in _split_selectors(sel):
        if "::" in part or not any(p in part for p, _ in _PSEUDO):
            continue  # a class after a pseudo-element would be invalid
        for p, cls in _PSEUDO:
            part = part.replace(p, cls)
        out.append(part.strip())
    return ", ".join(out)


def _force_states(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)

    def rule(m):
        ws, sel, body = m.groups()
        forced = _forced(sel)
        # repeated as its own rule right after the original, so an odd selector can only drop the copy
        return f"{ws}{sel}{{{body}}}" + (f"\n{forced}{{{body}}}" if forced else "")

    return _RULE.sub(rule, css)


def _read(*path):
    with open(frappe.get_app_path("restaurant_pos", *path), encoding="utf-8") as f:
        return f.read()


def _stylesheets():
    files = [("public", "css", "rpos.css")] + [
        ("public", "css", "rpos-theme", f"{f}.css") for f in THEME
    ]
    return "".join(f"<style>{_force_states(_read(*p))}</style>" for p in files)


# ------------------------------------------------------------------ markup helpers


def ic(name):
    if not _icons:
        src = _read("restaurant_pos", "page", "rpos", "rpos.js")
        block = src[
            src.index("const RP_ICONS = {") : src.index(
                "\n};", src.index("const RP_ICONS = {")
            )
        ]
        _icons.update(
            re.findall(r"^\s*[\"']?([\w-]+)[\"']?:\s*'([^']*)'", block, flags=re.M)
        )
    return f'<svg class="rp-ic rp-i-{name}" viewBox="0 0 24 24" aria-hidden="true">{_icons.get(name, "")}</svg>'


def st(state):
    """(extra classes, extra attributes) for one state cell"""
    return {
        "hover": (" pv-hover", ""),
        "active": (" pv-active", ""),
        "focus": (" pv-focus", ""),
        "disabled": ("", " disabled"),
        "on": (" on", ""),
    }.get(state, ("", ""))


def matrix(title, rows, states=STATES):
    """rows: [(label, fn(state) -> html)]"""
    head = '<div class="pv-col"></div>' + "".join(
        f'<div class="pv-col">{lbl}</div>' for _, lbl in states
    )
    body = "".join(
        f'<div class="pv-row">{label}</div>'
        + "".join(f'<div class="pv-cell">{fn(s)}</div>' for s, _ in states)
        for label, fn in rows
    )
    return f'<h2 class="pv-h">{title}</h2><div class="pv-grid" style="--cols:{len(states)}">{head}{body}</div>'


def section(title, inner):
    return f'<h2 class="pv-h">{title}</h2>{inner}'


def btn(cls, label, icon=None):
    def f(s):
        c, a = st(s)
        return f'<button class="rp-btn {cls}{c}"{a}>{ic(icon) if icon else ""}{label}</button>'

    return f


# ------------------------------------------------------------------ sections


def _buttons():
    rows = [
        ("Default", btn("", " Floor", "back")),
        ("Primary", btn("primary", " Send to kitchen", "send")),
        ("Gold (folds to primary)", btn("gold", " Pay", "card")),
        ("Green (folds to primary)", btn("green", " Charge", "check")),
        ("Danger", btn("danger", " Reject", "x")),
        ("Danger solid", btn("danger solid", " Void bill", "trash")),
        ("Ghost", btn("ghost", " More", "more")),
        ("Small", btn("sm", " Export", "download")),
        ("Big", btn("big", " Pre-bill", "printer")),
        ("Icon", btn("icon", "", "check")),
        ("Toggled (.on)", btn("on", " Split bill", "users")),
    ]

    def pbtn(cls, label, icon):
        def f(s):
            c, a = st(s)
            return f'<button class="rp-pbtn {cls}{c}"{a}>{ic(icon)} {label}</button>'

        return f

    rows += [
        ("Floor quick", pbtn("", "Takeaway", "bag")),
        ("Floor quick primary", pbtn("primary", "New order", "plus")),
    ]
    return matrix("Buttons", rows, STATES[:5])


def _choices():
    def pill(s):
        c, a = st(s)
        return f'<div class="rp-pills"><button class="rp-pill{c}"{a}>Grills<small class="ar">مشاوي</small></button></div>'

    def seg(s):
        c, a = st(s)
        return f'<div class="rp-seg"><button class="{c.strip()}"{a}>Week</button><button>Month</button></div>'

    def opt(s):
        c, a = st(s)
        return f'<div class="rp-opts"><button class="rp-opt{c}"{a}>Customer changed mind</button></div>'

    def typ(s):
        c, a = st(s)
        return f'<div class="rp-types"><button class="rp-type{c}"{a}><b>Cashier</b><small>Takes payments</small></button></div>'

    def ptile(s):
        c, a = st(s)
        return f'<div class="rp-ptiles"><button class="rp-ptile{c}"{a}>{ic("card")}<span>Card</span>{"<em>SAR 246</em>" if s == "on" else ""}</button></div>'

    def fcard(s):
        c, a = st(s)
        return f'<div class="rp-pills"><button class="rp-fcard{c}"{a}><svg class="ring" viewBox="0 0 40 40"><circle class="bg" cx="20" cy="20" r="16"/><circle class="fg" cx="20" cy="20" r="16" stroke-dasharray="64 100"/><text x="20" y="23">64%</text></svg><span><b>Main hall</b><small>7 of 11 busy</small></span></button></div>'

    def lang(s):
        c, a = st(s)
        return f'<div class="rp-lang" style="width:170px"><button class="{c.strip()}"{a}>English</button><button lang="ar">العربية</button></div>'

    def resopt(s):
        c, a = st(s)
        return f'<div class="rp-res-tables"><button class="rp-opt{c}"{a}>T4 · 4</button></div>'

    return matrix(
        "Selection controls",
        [
            ("Category pill", pill),
            ("Segmented", seg),
            ("Option", opt),
            ("Type tile", typ),
            ("Payment tile", ptile),
            ("Floor tab", fcard),
            ("Language", lang),
            ("Booking table", resopt),
        ],
    )


def _inputs():
    def inp(s):
        c, a = st(s)
        return f'<input class="rp-input{c}"{a} placeholder="Guest name" value="{"Faisal" if s == "on" else ""}" style="width:100%">'

    def sel(s):
        c, a = st(s)
        return f'<select class="rp-input{c}"{a} style="width:100%"><option>Main hall</option></select>'

    def chk(s):
        c, a = st(s)
        checked = " checked" if s in ("on",) else ""
        return f'<label class="rp-check"><input type="checkbox" class="{c.strip()}"{a}{checked}> Print KOT</label>'

    def chk_on(s):
        c, a = st(s)
        return f'<label class="rp-check"><input type="checkbox" class="{c.strip()}"{a} checked> Import items</label>'

    def qty(s):
        c, a = st(s)
        return f'<div class="rp-qty"><button class="{c.strip()}"{a}>{ic("minus")}</button><span>2</span><button class="{c.strip()}"{a}>{ic("plus")}</button></div>'

    def search(s):
        c, a = st(s)
        return f'<div class="rp-searchbox" style="width:100%">{ic("search")}<input class="rp-input{c}"{a} placeholder="Search dishes"></div>'

    states = STATES[:5] + (("on", "Filled / checked"),)
    return matrix(
        "Inputs",
        [
            ("Text", inp),
            ("Select", sel),
            ("Search", search),
            ("Checkbox", chk),
            ("Checkbox, checked", chk_on),
            ("Qty stepper", qty),
        ],
        states,
    )


def _nav():
    def item(cls, label="Floors &amp; tables", icon="layout", badge=""):
        return f'<button class="rp-nav {cls}">{ic(icon)}<span class="t">{label}</span>{badge}</button>'

    side = (
        '<nav class="rp-side pv-side"><div class="rp-nav-g">Service</div>'
        + item("")
        + item("pv-hover", "Hover")
        + item("pv-active", "Pressed")
        + item("pv-focus", "Focus (keyboard)")
        + item("on", "Selected", "bag")
        + item("on pv-focus", "Selected + focus", "bag")
        + item("", "With count", "clipboard", '<span class="rp-dotn">4</span>')
        + item("", "With alert", "monitor", '<span class="rp-dotn bad">2</span>')
        + item(
            "on", "Selected + alert", "monitor", '<span class="rp-dotn bad">2</span>'
        )
        + "</nav>"
    )

    def hpill(tone, label, icon):
        return "".join(
            f'<button class="rp-hpill {tone}{st(s)[0]}">{ic(icon)}<span>{label}</span></button>'
            for s in ("rest", "hover", "focus")
        )

    head = (
        '<div class="pv-box" style="width:auto"><div class="rp-hstat" style="flex-wrap:wrap;gap:8px">'
        + hpill("ok", "Shift open", "lock")
        + hpill("warn", "No shift", "lock")
        + hpill("bad", "2 late", "monitor")
        + hpill("info", "3 waiting", "users")
        + "</div>"
        + f'<div style="margin-top:14px"><button class="rp-qsearch" style="width:420px">{ic("search")}<span>Search tables, orders, dishes...</span><kbd>Ctrl K</kbd></button></div>'
        + f'<div style="margin-top:8px"><button class="rp-qsearch pv-focus" style="width:420px">{ic("search")}<span>Focus</span><kbd>Ctrl K</kbd></button></div></div>'
    )
    return section(
        "Navigation, header pills, quick search",
        f'<div class="pv-wrap">{side}{head}</div>',
    )


def _badges():
    b = "".join(
        f'<span class="rp-badge {c}">{t}</span>'
        for c, t in (
            ("", "Station"),
            ("ok", "Ready"),
            ("warn", "Preparing"),
            ("bad", "Late"),
            ("info", "New"),
            ("dark", "Void"),
        )
    )
    b += f'<span class="rp-badge">{ic("clock")} 12m</span>'
    return section("Badges", f'<div class="pv-cell">{b}</div>')


def _items():
    def card(cls, name, img, price, extra="", dot="nv"):
        ph = (
            f'<img class="ph" src="{IMG}{img}.jpg" alt="">'
            if img
            else f'<span class="ph ini" style="--c:#43342f">{name[0]}</span>'
        )
        return (
            f'<button class="rp-item {cls}">{ph}{extra}<span class="bd"><span class="nm"><span class="rp-dot {dot}"></span>{name}</span>'
            f'<span class="ft"><span class="pr">{price}</span><span class="kc">{ic("flame")}640 kcal</span></span></span></button>'
        )

    cards = (
        card("", "Chicken Kabsa", "chicken-kabsa", "SAR 42.00")
        + card("pv-hover", "Hover", "lamb-mandi", "SAR 68.00")
        + card("pv-active", "Pressed", "hummus", "SAR 18.00", dot="")
        + card("pv-focus", "Focus", "fattoush", "SAR 22.00", dot="")
        + card(
            "",
            "In cart + signature",
            "kunafa",
            "SAR 26.00",
            '<span class="sig">Signature</span><span class="qtyb">2</span>',
            dot="",
        )
        + card("na", "Sold out", "mixed-grill", "Sold out")
        + card("", "No photo", "", "SAR 28.00", dot="egg")
    )
    return section(
        "Menu items",
        f'<div class="rp-items" style="grid-template-columns:repeat(auto-fill,minmax(170px,1fr))">{cards}</div>',
    )


def _tables():
    T = (
        ("T1", "Available", "", "4 seats", ""),
        ("T2", "Seated", "", "2 · 4m", ""),
        ("T3", "Dining", "", "4 · 38m", "SAR 312"),
        ("T4", "Billed", "", "3 · 61m", "SAR 188"),
        ("T5", "Reserved", "", "19:30", ""),
        ("T6", "Cleaning", "", "", ""),
        ("T7", "Dining", "late", "6 · 92m", "SAR 540"),
        ("T8", "Dining", "sel", "4 · 12m", "SAR 96"),
        ("T9", "Available", "pv-hover", "Hover", ""),
        ("R1", "Available Round pv-focus", "", "Focus", ""),
    )
    pts = "".join(
        f'<button class="rp-pt {s} {x}" style="left:{1 + i * 9.8}%;top:18%;width:8.6%;height:64%"><b>{n}</b><span class="m">{m}</span>{f"<span class=a>{a}</span>" if a else ""}</button>'
        for i, (n, s, x, m, a) in enumerate(T)
    )
    legend = "".join(
        f'<span><i class="lg {c}"></i>{lbl}</span>'
        for c, lbl in (
            ("", "Free"),
            ("Seated", "Seated"),
            ("Dining", "Dining"),
            ("Billed", "Billed"),
            ("Reserved", "Reserved"),
            ("Cleaning", "Cleaning"),
            ("late", "Late"),
        )
    )

    def tcard(stt, n, extra=""):
        return f'<button class="rp-tcard {stt} {extra}" style="width:150px"><b>{n}</b><small>{stt.split()[0]}</small></button>'

    tcards = (
        "".join(
            tcard(s, n)
            for s, n in (
                ("Available", "T1"),
                ("Seated", "T2"),
                ("Dining", "T3"),
                ("Billed", "T4"),
                ("Reserved", "T5"),
                ("Cleaning", "T6"),
            )
        )
        + tcard("Dining late", "T7")
        + tcard("Available pv-hover", "Hover")
        + tcard("Available pv-focus", "Focus")
    )
    return section(
        "Tables (plan, list, legend)",
        f'<div class="rp-legend" style="margin-bottom:10px">{legend}</div><div class="rp-plan-wrap pv-plan"><div class="rp-plan">{pts}</div></div><div class="pv-wrap" style="margin-top:14px">{tcards}</div>',
    )


def _kds():
    def kot(cls, tbl, mins, label, btn_cls):
        return (
            f'<div class="rp-kot {cls}"><div class="rp-kot-h"><div class="nm"><div><b>{tbl}</b><small> · Dine-in · Sara</small></div></div><span class="timer rp-num">{mins}</span></div>'
            f'<div class="rp-kot-i"><span class="q">2</span>Chicken Kabsa<div class="s">Extra rice</div></div><div class="rp-kot-i"><span class="q">1</span>Fattoush<div class="nt">Allergy: nuts</div></div>'
            f'<div class="rp-kot-f"><button class="rp-btn {btn_cls} big block">{ic("check")} {label}</button></div></div>'
        )

    k = (
        kot("", "Table 3", "02:10", "Start", "primary")
        + kot("Preparing", "Table 12", "08:45", "Ready", "green")
        + kot("Ready", "Takeaway #41", "11:02", "Served", "primary")
        + kot("late", "HungerStation #8812", "24:30", "Start", "primary")
    )
    return section(
        "Kitchen tickets (new, preparing, ready, late)",
        f'<div class="rp-kds" style="grid-template-columns:repeat(4,minmax(0,1fr))">{k}</div>',
    )


def _surfaces():
    days = (
        (12, "Fri"),
        (15, "Sat"),
        (11, "Sun"),
        (13, "Mon"),
        (14, "Tue"),
        (16, "Wed"),
        (18, "Thu"),
    )
    trend = "".join(
        f'<div class="c {"today" if i == 6 else "wk" if i > 3 else ""}"><span class="v">{v}k</span><i style="height:{v * 5}%"></i><span class="d">{d}</span></div>'
        for i, (v, d) in enumerate(days)
    )
    card = (
        '<div class="rp-card" style="width:360px"><div class="rp-card-h"><div><h3>Sales this week</h3><small class="rp-muted">Net, by day</small></div>'
        '<div class="acts"><div class="rp-seg"><button class="on">Week</button><button>Month</button></div></div></div>'
        f'<div class="rp-card-b"><div class="rp-trend">{trend}</div></div></div>'
    )
    hb = "".join(
        f'<div class="rp-hbar"><span class="l">{lbl}</span><span class="t"><i class="{t}" style="width:{w}%"></i></span><b class="rp-num">{v}</b></div>'
        for lbl, w, v, t in (
            ("Dine-in", 92, "SAR 9,840", ""),
            ("Takeaway", 48, "SAR 4,120", ""),
            ("Catering", 12, "SAR 1,000", "warn"),
        )
    )
    bars = f'<div class="rp-card" style="width:360px"><div class="rp-card-h"><h3>Sales by channel</h3></div><div class="rp-card-b"><div class="rp-hbars">{hb}</div></div></div>'
    empty = f'<div class="rp-card" style="width:300px"><div class="rp-empty">{ic("receipt")}<b>No open bills</b><p>Bills appear here when a table asks for the check.</p></div></div>'
    notes = (
        '<div style="width:320px;display:grid;gap:10px">'
        '<div class="rp-finding">Kitchen is 2 minutes slower than usual at lunch.</div>'
        f'<div class="ks-alert" style="display:flex;gap:10px;padding:10px 12px;border-radius:10px">{ic("bell")}<span>ZATCA onboarding is not finished: invoices are not reported yet.</span></div>'
        f'<div class="rp-plat-intro" style="padding-bottom:10px"><p>Connect delivery platforms to receive orders here.</p><div class="rp-plat-warn">{ic("bell")} Webhook secret missing</div></div>'
        '<div class="rp-total" style="padding:0"><span>Total</span><b>SAR 246.00</b></div>'
        "</div>"
    )
    toast = '<div class="pv-fixed" style="height:120px;width:340px"><div class="rp-toast">Sent 5 items to kitchen</div></div>'
    return section(
        "Surfaces", f'<div class="pv-wrap">{card}{bars}{empty}{notes}{toast}</div>'
    )


def _modal():
    tiles = "".join(
        f'<button class="rp-ptile {"on" if i == 1 else ""}">{ic(c)}<span>{lbl}</span>{"<em>SAR 246</em>" if i == 1 else ""}</button>'
        for i, (c, lbl) in enumerate(
            (("percent", "Cash"), ("card", "Card"), ("gift", "Voucher"))
        )
    )
    m = (
        f'<div class="rp-modal-bg"><div class="rp-modal"><div class="rp-modal-h"><h3>Payment · Table 12</h3><button class="rp-x">{ic("x")}</button></div>'
        f'<div class="rp-modal-b"><div class="rp-ptiles">{tiles}</div><div class="rp-field" style="margin-top:12px"><label>Reference</label><input placeholder="Card slip number"></div>'
        f'<label class="rp-check"><input type="checkbox" checked> Print receipt</label></div>'
        f'<div class="rp-modal-f"><span class="grow rp-muted">Card terminal ready</span><button class="rp-btn">Cancel</button><button class="rp-btn green big rp-charge">{ic("check")} Charge SAR 246.00</button></div></div></div>'
    )
    return section("Modal", f'<div class="pv-fixed">{m}</div>')


def _swatches():
    names = (
        "red-50 red-100 red-300 red-500 red-600 red-700 red-800 amber-100 amber-300 amber-500 amber-700 cream-50 cream-100 cream-200 cream-300 cream-400 "
        "esp-100 esp-300 esp-500 esp-700 esp-900 st-new-dot st-cook-dot st-ready-dot st-served-dot st-late-dot success warning danger info"
    ).split()
    sw = "".join(
        f'<div class="pv-sw"><i style="background:var(--{n})"></i><span>--{n}</span></div>'
        for n in names
    )
    sw += '<div class="pv-sw"><i style="background:var(--grad-red)"></i><span>--grad-red</span></div>'
    return section("Tokens", f'<div class="pv-swatches">{sw}</div>')


def _panel(dark, lang):
    other = "en" if lang == "ar" else "ar"
    top = (
        f'<div class="rp-pv-top"><h1>{"Dark" if dark else "Light"} · Ember &amp; Cream</h1>'
        + (
            ""
            if dark
            else f'<a href="/rpos-theme-preview?lang={other}">{"English (LTR)" if other == "en" else "العربية (RTL)"}</a>'
        )
        + "</div>"
    )
    note = (
        '<p class="rp-pv-note">Dark tokens only: the dark component pass is Step 5, and the app has no dark switch yet.</p>'
        if dark
        else '<p class="rp-pv-note">Every control in every state. Hover, pressed and focus are forced copies of the real '
        ":hover, :active and :focus-visible rules. Hover over or tab to anything to compare it with the live behaviour.</p>"
    )
    parts = (
        _swatches,
        _buttons,
        _choices,
        _inputs,
        _nav,
        _badges,
        _items,
        _tables,
        _kds,
        _surfaces,
        _modal,
    )
    return (
        (
            '<div class="rpos rp-pv pv-dark" data-theme="dark">'
            if dark
            else '<div class="rpos rp-pv">'
        )
        + top
        + note
        + "".join(p() for p in parts)
        + "</div>"
    )
