"""Everything the admin can edit: defaults, validation, and the helpers templates use."""
import json
import re
import secrets
import sqlite3
import time
from datetime import UTC
from urllib.parse import quote

from flask import g
from markupsafe import Markup

from .db import db, now_iso

SECTION_KEYS = ["story", "family", "candle", "life", "gallery", "visit"]
LIMITS = {"chapters": 8, "family": 20, "events": 40, "gallery": 60, "event_photos": 30}
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# key: (English, Malayalam). Admin > Texts and labels can override every one of these.
STRINGS = {
    "menu": ("Menu", "മെനു"), "close": ("Close", "അടയ്ക്കുക"), "language": ("Language", "ഭാഷ"),
    "in_memory_of": ("In loving memory of", "സ്നേഹസ്മരണയിൽ"), "name_ph": ("Her Full Name", "അമ്മയുടെ പൂർണ്ണനാമം"),
    "portrait": ("Portrait", "ഛായാചിത്രം"), "light_candle": ("Light a candle", "മെഴുകുതിരി കൊളുത്തുക"),
    "sec_story": ("Her story", "അമ്മയുടെ ജീവിതകഥ"), "sec_family": ("Her family", "അമ്മയുടെ കുടുംബം"),
    "sec_life": ("Her life", "അമ്മയുടെ ജീവിതം"), "sec_gallery": ("Photographs and videos", "ചിത്രങ്ങളും വീഡിയോകളും"),
    "sec_visit": ("Visit and remember", "സന്ദർശിക്കാം, ഓർക്കാം"),
    "dock_story": ("Story", "കഥ"), "dock_family": ("Family", "കുടുംബം"), "dock_visit": ("Visit", "സന്ദർശനം"),
    "dock_candle": ("Candle", "തിരി"), "dock_life": ("Life", "ജീവിതം"), "dock_photos": ("Photos", "ചിത്രങ്ങൾ"), "dock_contact": ("Contact", "ബന്ധപ്പെടുക"),
    "candle_lead": ("Strike a match and leave a light for her.", "തീപ്പെട്ടിക്കോൽ ഉരച്ച് അമ്മയ്ക്കായി ഒരു തിരി തെളിക്കൂ."),
    "candle_note": ("A candle stays lit for up to {hours} hours. The wall shows up to {max} candles; the oldest are retired first.",
                    "ഒരു തിരി പരമാവധി {hours} മണിക്കൂർ വരെ കത്തിനിൽക്കും. ചുമരിൽ {max} തിരികൾ വരെ കാണാം; ഏറ്റവും പഴയവ ആദ്യം മാറ്റും."),
    "name_label": ("Your name (optional)", "നിങ്ങളുടെ പേര് (ഐച്ഛികം)"),
    "name_hint": ("Your name appears on the candle wall. Leave it blank to light a candle anonymously.", "നിങ്ങളുടെ പേര് മെഴുകുതിരി ചുമരിൽ കാണും. പേര് വേണ്ടെങ്കിൽ ഒഴിച്ചിടുക."),
    "btn_light": ("Light the candle", "തിരി തെളിക്കുക"), "btn_lit": ("Candle lit", "തിരി തെളിഞ്ഞു"),
    "st_idle": ("Your candle is not lit yet.", "നിങ്ങളുടെ തിരി ഇതുവരെ തെളിച്ചിട്ടില്ല."),
    "st_prep": ("Preparing the candle…", "തിരി ഒരുക്കുന്നു…"), "st_match": ("Striking a match…", "തീപ്പെട്ടിക്കോൽ ഉരയ്ക്കുന്നു…"),
    "st_done": ("Your candle is burning. Rest in peace.", "നിങ്ങളുടെ തിരി കത്തുന്നു. നിത്യശാന്തി നേരുന്നു."),
    "st_rate": ("A candle was lit from this network a moment ago. Please try again in a few minutes.", "ഈ നെറ്റ്‌വർക്കിൽ നിന്ന് ഇപ്പോൾ തന്നെ ഒരു തിരി തെളിച്ചു. കുറച്ചു മിനിറ്റിനു ശേഷം വീണ്ടും ശ്രമിക്കുക."),
    "st_fail": ("The candle could not be lit and nothing was saved. Please try again.", "തിരി തെളിക്കാനായില്ല, ഒന്നും സേവ് ചെയ്തിട്ടില്ല. വീണ്ടും ശ്രമിക്കുക."),
    "wall_empty": ("No candles are burning yet.", "ഇപ്പോൾ ഒരു തിരിയും കത്തുന്നില്ല."),
    "wall_one": ("1 candle is burning", "ഒരു തിരി കത്തുന്നു"), "wall_many": ("{n} candles are burning", "{n} തിരികൾ കത്തുന്നു"),
    "anonymous": ("Anonymous", "അജ്ഞാതർ"),
    "resting_place": ("Resting place", "അന്ത്യവിശ്രമസ്ഥലം"), "memorial_service": ("Memorial service", "അനുസ്മരണ ശുശ്രൂഷ"),
    "anniversary": ("Anniversary", "ചരമവാർഷികം"), "open_maps": ("Open in Maps", "മാപ്പിൽ തുറക്കുക"),
    "photo": ("Photograph", "ഫോട്ടോ"), "video": ("Video", "വീഡിയോ"),
    "prev": ("Previous photograph", "മുമ്പത്തെ ഫോട്ടോ"), "next": ("Next photograph", "അടുത്ത ഫോട്ടോ"),
    "footer_title": ("Forever in our hearts", "എന്നും ഞങ്ങളുടെ ഹൃദയത്തിൽ"), "family_of": ("The family of {name}", "{name} കുടുംബം"),
    "contact_btn": ("Contact us", "ഞങ്ങളെ ബന്ധപ്പെടുക"),
    "contact_note": ("This opens your email app. It is an ordinary email, not private messaging.", "ഇത് നിങ്ങളുടെ ഇമെയിൽ ആപ്പ് തുറക്കും. ഇത് സാധാരണ ഇമെയിലാണ്, സ്വകാര്യ സന്ദേശമല്ല."),
    "privacy_line": ("We store your IP address, browser User-Agent, browser language, referrer origin (when provided), and visit timestamp and source (QR-tagged or direct link) in private visit logs for the family administrator. Logs are automatically pruned after {days} days (90 days by default). No third-party analytics or ads are used; your language choice is saved on your device.",
                     "സന്ദർശന ലോഗുകളിൽ നിങ്ങളുടെ IP വിലാസം, ബ്രൗസറിന്റെ User-Agent, ബ്രൗസർ ഭാഷ, റഫററിന്റെ ഉറവിടം (ലഭ്യമെങ്കിൽ), സന്ദർശന സമയവും ഉറവിടവും (QR അല്ലെങ്കിൽ നേരിട്ടുള്ള ലിങ്ക്) കുടുംബ അഡ്മിനിസ്ട്രേറ്റർക്കായി സ്വകാര്യമായി സൂക്ഷിക്കുന്നു. ലോഗുകൾ {days} ദിവസത്തിന് ശേഷം സ്വയമേവ നീക്കം ചെയ്യും (സ്ഥിരമായി 90 ദിവസം). മൂന്നാം കക്ഷി അനലിറ്റിക്സോ പരസ്യങ്ങളോ ഉപയോഗിക്കുന്നില്ല; ഭാഷാ തിരഞ്ഞെടുപ്പ് നിങ്ങളുടെ ഉപകരണത്തിൽ സൂക്ഷിക്കുന്നു."),
    "ownership": ("Photographs and words on this page belong to the family.", "ഈ പേജിലെ ചിത്രങ്ങളും വാക്കുകളും കുടുംബത്തിന്റേതാണ്."),
    "rights": ("All rights reserved.", "എല്ലാ അവകാശങ്ങളും നിക്ഷിപ്തം."), "admin_link": ("Admin", "അഡ്മിൻ"),
}
JS_KEYS = ["st_idle", "st_prep", "st_match", "st_done", "st_rate", "st_fail", "wall_empty", "wall_one", "wall_many", "anonymous", "btn_light", "btn_lit"]


def _uid():
    return secrets.token_hex(4)


def _bi(en="", ml=""):
    return {"en": en, "ml": ml}


def default_site():
    return {
        "name": "", "born": "", "died": "", "quote": _bi(),
        "verse": _bi("“I am the resurrection and the life.”", "“ഞാൻ തന്നെ പുനരുത്ഥാനവും ജീവനും ആകുന്നു.”"), "verse_ref": _bi("John 11:25", "യോഹന്നാൻ 11:25"),
        "portrait": "", "bio": _bi(),
        "chapters": [{"id": _uid(), "title": _bi(a, b), "text": _bi()} for a, b in [("Early years", "ബാല്യകാലം"), ("Family and home", "കുടുംബവും വീടും"), ("Faith and kindness", "വിശ്വാസവും കരുണയും")]],
        "family": [{"id": _uid(), "role": _bi(a, b), "name": "", "photo": ""} for a, b in [("Husband", "ഭർത്താവ്"), ("First child", "ആദ്യത്തെ കുഞ്ഞ്"), ("Second child", "രണ്ടാമത്തെ കുഞ്ഞ്")]],
        "events": [{"id": _uid(), "year": "", "title": _bi(a, b), "text": _bi(), "photo": "", "photos": []} for a, b in [("Born", "ജനനം"), ("Marriage", "വിവാഹം"), ("Her first child", "ആദ്യത്തെ കുഞ്ഞ്"), ("Her second child", "രണ്ടാമത്തെ കുഞ്ഞ്"), ("What she achieved", "അമ്മയുടെ നേട്ടങ്ങൾ")]],
        "gallery": [], "video": {"media": "", "caption": _bi()},
        "visit": {"rest_name": "", "rest_addr": "", "service_date": "", "service_time": "", "service_place": "", "anniv": _bi()},
        "contact": {"email": ""}, "candle_bg": "",
        "layout": [{"key": k, "on": True} for k in SECTION_KEYS],
    }


# ---------- storage ----------
def _get(con, key):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else None


def _put(con, key, obj):
    con.execute("INSERT INTO settings VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at", (key, json.dumps(obj, ensure_ascii=False), now_iso()))


def get_site(con=None):
    if con is None and "site" in g:
        return g.site
    con = con or db()
    d = default_site()
    for k, v in (_get(con, "site") or {}).items():
        d[k] = {**d[k], **v} if isinstance(v, dict) and isinstance(d.get(k), dict) else v
    for e in d.get("events", []):
        if isinstance(e, dict):
            pts = [p for p in (e.get("photos") or []) if isinstance(p, str) and p]
            if e.get("photo") and e["photo"] not in pts:
                pts.insert(0, e["photo"])
            e["photos"] = pts
            e["photo"] = pts[0] if pts else ""
    if con is db():
        g.site = d
    return d


def get_strings(con=None):
    if con is None and "strings" in g:
        return g.strings
    over = _get(con or db(), "strings") or {}
    out = {}
    for k, (en, ml) in STRINGS.items():
        o = over.get(k) or {}
        out[k] = {"en": o.get("en") or en, "ml": o.get("ml") or ml, "den": en, "dml": ml}
    if con is None:
        g.strings = out
    return out


# ---------- validation ----------
def _s(v, n=200):
    return _CTRL.sub("", str(v)).strip()[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _b(v, n):
    v = v if isinstance(v, dict) else {}
    return {"en": _s(v.get("en"), n), "ml": _s(v.get("ml"), n)}


def _id(v):
    return v if isinstance(v, str) and re.fullmatch(r"[a-f0-9]{8}", v) else _uid()


def _lst(v, n, label):
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError(f"Invalid {label} list.")  # noqa: TRY004
    if len(v) > n:
        raise ValueError(f"At most {n} {label} are allowed.")
    return [x for x in v if isinstance(x, dict)]


def _media(con, v, kind):
    if not isinstance(v, str) or not re.fullmatch(r"[a-f0-9]{32}", v):
        return ""
    r = con.execute("SELECT kind FROM media WHERE id=?", (v,)).fetchone()
    return v if r and r["kind"] == kind else ""


def _identity(d, con):
    return {"name": _s(d.get("name"), 80), "born": _s(d.get("born"), 30), "died": _s(d.get("died"), 30), "quote": _b(d.get("quote"), 240),
            "verse": _b(d.get("verse"), 200), "verse_ref": _b(d.get("verse_ref"), 60), "portrait": _media(con, d.get("portrait"), "image")}


def _story(d, con):
    items = _lst(d.get("chapters"), LIMITS["chapters"], "chapters")
    return {"bio": _b(d.get("bio"), 4000), "chapters": [{"id": _id(c.get("id")), "title": _b(c.get("title"), 60), "text": _b(c.get("text"), 3000)} for c in items]}


def _family(d, con):
    items = _lst(d.get("family"), LIMITS["family"], "family members")
    return {"family": [{"id": _id(c.get("id")), "role": _b(c.get("role"), 60), "name": _s(c.get("name"), 80), "photo": _media(con, c.get("photo"), "image")} for c in items]}


def _life(d, con):
    out = []
    for c in _lst(d.get("events"), LIMITS["events"], "timeline events"):
        single = _media(con, c.get("photo"), "image")
        raw_list = c.get("photos")
        if raw_list is not None and not isinstance(raw_list, list):
            raise ValueError("Invalid event photos list.")
        raw_list = raw_list or []
        if len(raw_list) > LIMITS["event_photos"]:
            raise ValueError(f"At most {LIMITS['event_photos']} photos per timeline event are allowed.")
        photos = []
        for p in raw_list:
            mp = _media(con, p, "image")
            if mp and mp not in photos:
                photos.append(mp)
        if single and single not in photos:
            photos.insert(0, single)
        elif not single and photos:
            single = photos[0]
        out.append({
            "id": _id(c.get("id")),
            "year": _s(c.get("year"), 30),
            "title": _b(c.get("title"), 80),
            "text": _b(c.get("text"), 800),
            "photo": single,
            "photos": photos,
        })
    return {"events": out}


def _gallery(d, con):
    v = d.get("video") if isinstance(d.get("video"), dict) else {}
    items = _lst(d.get("gallery"), LIMITS["gallery"], "gallery photographs")
    return {"gallery": [{"id": _id(c.get("id")), "media": _media(con, c.get("media"), "image"), "caption": _b(c.get("caption"), 120)} for c in items],
            "video": {"media": _media(con, v.get("media"), "video"), "caption": _b(v.get("caption"), 120)}}


def _visit(d, con):
    em = _s(d.get("email"), 120)
    if em and not EMAIL.match(em):
        raise ValueError("Enter a valid email address, or leave it empty.")
    return {"visit": {"rest_name": _s(d.get("rest_name"), 120), "rest_addr": _s(d.get("rest_addr"), 240), "service_date": _s(d.get("service_date"), 60),
                      "service_time": _s(d.get("service_time"), 40), "service_place": _s(d.get("service_place"), 120), "anniv": _b(d.get("anniv"), 300)},
            "contact": {"email": em}}


def _candle(d, con):
    return {"candle_bg": _media(con, d.get("candle_bg"), "image")}


def _layout(d, con):
    seen, out = set(), []
    for x in _lst(d.get("layout"), 12, "layout sections"):
        k = x.get("key")
        if k in SECTION_KEYS and k not in seen:
            on_val = x.get("on")
            if not isinstance(on_val, bool):
                raise ValueError("Section visibility must be true or false.")
            seen.add(k)
            out.append({"key": k, "on": on_val})
    return {"layout": out + [{"key": k, "on": True} for k in SECTION_KEYS if k not in seen]}


SECTIONS = {"identity": _identity, "story": _story, "family": _family, "life": _life, "gallery": _gallery, "visit": _visit, "candle": _candle, "layout": _layout}


def media_refs(site):
    ids = {site["portrait"], site["candle_bg"], site["video"]["media"]}
    ids |= {x["photo"] for x in site["family"]} | {x.get("photo", "") for x in site["events"]} | {x["media"] for x in site["gallery"]}
    for x in site["events"]:
        ids |= set(x.get("photos") or [])
    return {i for i in ids if i}


def save_section(con, name, data, retries=3):
    if name != "strings" and name not in SECTIONS:
        raise ValueError("Unknown section.")
    if not isinstance(data, dict):
        raise ValueError("Invalid section data.")  # noqa: TRY004

    for attempt in range(retries):
        try:
            con.execute("BEGIN IMMEDIATE")
            if name == "strings":
                strings = data.get("strings")
                if strings is not None and not isinstance(strings, dict):
                    raise ValueError("Invalid strings data.")
                over = {}
                for k, v in (strings or {}).items():
                    if k in STRINGS and isinstance(v, dict):
                        en, ml = _s(v.get("en"), 400), _s(v.get("ml"), 400)
                        if (en and en != STRINGS[k][0]) or (ml and ml != STRINGS[k][1]):
                            over[k] = {"en": en, "ml": ml}
                _put(con, "strings", over)
                con.execute("COMMIT")
                g.pop("strings", None)
                return {}
            site = get_site(con)
            upd = SECTIONS[name](data, con)
            site.update(upd)
            _put(con, "site", site)
            con.execute("COMMIT")
            g.pop("site", None)
            return upd
        except sqlite3.OperationalError as e:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if ("locked" in str(e).lower() or "busy" in str(e).lower()) and attempt < retries - 1:
                time.sleep(0.05 * (2 ** attempt))
                continue
            raise
        except Exception:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise


# ---------- helpers used by templates ----------
def T(key, **fmt):
    s = get_strings()[key]
    return Markup('<span data-l="en">{0}</span><span data-l="ml">{1}</span>').format(
        _fill(s["en"], fmt), _fill(s["ml"] or s["en"], fmt)
    )


def _fill(t, fmt):
    for k, v in fmt.items():
        t = t.replace("{" + k + "}", str(v))
    return t


def L(b):
    en, ml = b.get("en", ""), b.get("ml", "")
    return Markup('<span data-l="en">{0}</span><span data-l="ml">{1}</span>').format(en or ml, ml or en)


def A(attr, key, **fmt):
    s = get_strings()[key]
    en, ml = _fill(s["en"], fmt), _fill(s["ml"] or s["en"], fmt)
    return Markup(' data-a="{0}" data-en="{1}" data-ml="{2}" {0}="{1}"').format(attr, en, ml)


def media_map():
    if "media" not in g:
        from .media import all_media
        g.media = all_media(db())
    return g.media


def has(b):
    return bool(b.get("en") or b.get("ml"))


def view(site, cfg):
    mm = media_map()
    ev = []
    for e in site["events"]:
        valid_photos = [p for p in (e.get("photos") or ([e["photo"]] if e.get("photo") else [])) if p in mm]
        if e["year"] or has(e["text"]) or valid_photos:
            ev.append({**e, "photos": valid_photos, "photo": valid_photos[0] if valid_photos else ""})
    fam = [f for f in site["family"] if f["name"] or f["photo"] in mm]
    chs = [c for c in site["chapters"] if has(c["text"])]
    gal = [x for x in site["gallery"] if x["media"] in mm]
    vid = mm.get(site["video"]["media"])
    v = site["visit"]
    visit = any([v["rest_name"], v["rest_addr"], v["service_date"], v["service_time"], v["service_place"], has(v["anniv"])])
    present = {"story": bool(has(site["bio"]) or chs), "family": bool(fam), "candle": True, "life": bool(ev), "gallery": bool(gal or vid), "visit": visit}
    order = [x["key"] for x in site["layout"] if x["on"] and present.get(x["key"])]
    addr = v["rest_addr"].strip()
    maps = "https://www.google.com/maps/search/?api=1&query=" + quote(addr) if len(addr) >= 6 else ""
    return {"events": ev, "family": fam, "chapters": chs, "gallery": gal, "video": vid, "sections": order, "maps_url": maps, "email": site["contact"]["email"]}


def register(app):
    from datetime import datetime
    app.jinja_env.globals.update(T=T, L=L, A=A, has=has, M=lambda i: media_map().get(i), year=lambda: datetime.now(UTC).year)

