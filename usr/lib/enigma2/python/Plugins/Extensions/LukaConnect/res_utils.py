# -*- coding: utf-8 -*-
import os
import re
import struct
import zlib

try:
    from enigma import getDesktop, ePoint, eSize  # type: ignore
except ImportError:
    def getDesktop(n):
        return None
    ePoint = None
    eSize = None

SCALE_FACTOR = 4.0 / 3.0
PLUGIN_VERSION = "1.7.0"

THEME_COLORS = {
    "cyan": {"hex": "#00E5FF", "rgb": (0, 229, 255), "label": "Cyan Neon"},
    "red": {"hex": "#E50914", "rgb": (229, 9, 20), "label": "Netflix Red"},
    "blue": {"hex": "#2979FF", "rgb": (41, 121, 255), "label": "Royal Blue"},
    "green": {"hex": "#76FF03", "rgb": (118, 255, 3), "label": "Emerald Green"},
    "gold": {"hex": "#FFD600", "rgb": (255, 214, 0), "label": "Cinema Gold"},
    "orange": {"hex": "#FF9100", "rgb": (255, 145, 0), "label": "Warm Orange"},
    "purple": {"hex": "#D500F9", "rgb": (213, 0, 249), "label": "Vibrant Purple"},
    "pink": {"hex": "#FF4081", "rgb": (255, 64, 129), "label": "Hot Pink"},
    "teal": {"hex": "#1DE9B6", "rgb": (29, 233, 182), "label": "Deep Teal"},
    "crimson": {"hex": "#FF1744", "rgb": (255, 23, 68), "label": "Ruby Crimson"},
}

THEME_CHOICES = [(k, v["label"]) for k, v in THEME_COLORS.items()]

BG_COLORS = {
    "midnight":     {"bg": "#10121A", "card": "#151722", "header": "#181D26", "label": "Midnight Dark"},
    "deep_blue":    {"bg": "#081428", "card": "#0D1E3A", "header": "#12284B", "label": "Deep Blue"},
    "deep_red":     {"bg": "#1E080D", "card": "#2B0D14", "header": "#38121B", "label": "Deep Red"},
    "deep_green":   {"bg": "#071C12", "card": "#0C2A1C", "header": "#113826", "label": "Deep Green"},
    "slate_gray":   {"bg": "#1E2229", "card": "#272C36", "header": "#313744", "label": "Slate Gray"},
    "charcoal":     {"bg": "#0B0B0D", "card": "#141418", "header": "#1C1C22", "label": "Charcoal Black"},
    "deep_purple":  {"bg": "#160B24", "card": "#211136", "header": "#2C1747", "label": "Deep Purple"},
    "deep_teal":    {"bg": "#071D20", "card": "#0C2A2F", "header": "#12383F", "label": "Deep Teal"},
    "deep_brown":   {"bg": "#1C120B", "card": "#291B11", "header": "#362417", "label": "Warm Espresso"},
    "royal_indigo": {"bg": "#0E102B", "card": "#161940", "header": "#1E2356", "label": "Royal Indigo"},
}

BG_COLOR_CHOICES = [(k, v["label"]) for k, v in BG_COLORS.items()]

PLAYER_TYPE_CHOICES = [
    ("modern", "Modern Player"),
    ("classic", "Classic Player"),
]

INFOBAR_STYLE_CHOICES = [
    ("modern", "Modern Card"),
    ("netflix", "Netflix Cinema"),
    ("minimal", "Compact Glass"),
]

LOGO_POSITION_CHOICES = [
    ("top_right", "Top Right"),
    ("top_left", "Top Left"),
]

SUB_LANG_CHOICES = [
    ("ar", "Arabic"),
    ("en", "English"),
    ("de", "German"),
    ("fr", "French"),
    ("it", "Italian"),
    ("sp", "Spanish"),
    ("tr", "Turkish"),
    ("sq", "Albanian"),
    ("sr", "Serbian"),
    ("hr", "Croatian"),
    ("el", "Greek"),
    ("ro", "Romanian"),
    ("bg", "Bulgarian"),
    ("pt", "Portuguese"),
]

AUDIO_LANG_CHOICES = [
    ("en", "English"),
    ("ar", "Arabic"),
    ("fr", "French"),
    ("es", "Spanish"),
    ("de", "German"),
    ("it", "Italian"),
    ("tr", "Turkish"),
    ("hi", "Hindi"),
    ("ru", "Russian"),
    ("el", "Greek"),
    ("pt", "Portuguese"),
    ("auto", "Stream Default"),
]

AUDIO_LANG_ALIASES = {
    "en": {"en", "eng", "english", "orig", "original"},
    "ar": {"ar", "ara", "arabic", "arab", "عربي", "العربية"},
    "fr": {"fr", "fre", "fra", "french", "francais", "français", "vf", "vff", "truefrench"},
    "es": {"es", "spa", "sp", "spanish", "espanol", "español", "latino", "castellano"},
    "de": {"de", "ger", "deu", "german", "deutsch"},
    "it": {"it", "ita", "italian", "italiano"},
    "tr": {"tr", "tur", "turkish", "turkce", "türkçe"},
    "hi": {"hi", "hin", "hindi"},
    "ru": {"ru", "rus", "russian", "русский", "russe"},
    "el": {"el", "gre", "ell", "greek", "ελληνικά"},
    "pt": {"pt", "por", "portuguese", "portugues", "português", "ptbr"},
    "uk": {"uk", "ukr", "ukrainian", "українська"},
    "ro": {"ro", "rum", "ron", "romanian", "romana", "română"},
    "bg": {"bg", "bul", "bulgarian", "български"},
}


def _tokenize_lang(val):
    s = str(val or "").strip().lower()
    if not s:
        return []
    tokens = [t for t in re.split(r"[^a-z0-9\u0400-\u04ff\u0600-\u06ff\u0370-\u03ff]+", s) if t]
    if "-" in s or "_" in s:
        parts = [p for p in re.split(r"[-_\s]+", s) if p]
        for p in parts:
            if p not in tokens:
                tokens.append(p)
    return tokens


def audio_lang_matches(target_lang, lang_code="", name=""):
    """Returns True when lang_code or track name cleanly matches target_lang without false substrings."""
    target = str(target_lang or "").strip().lower()
    if not target or target == "auto":
        return False
    aliases = set(AUDIO_LANG_ALIASES.get(target, {target}))
    aliases.add(target)

    for raw in (lang_code, name):
        s = str(raw or "").strip().lower()
        if not s:
            continue
        if s in aliases:
            return True
        tokens = _tokenize_lang(s)
        if not tokens:
            continue
        if tokens[0] in aliases:
            return True
        for tok in tokens:
            if tok in aliases:
                return True
    return False


def get_audio_lang():
    valid = {k for k, _ in AUDIO_LANG_CHOICES}
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "audio_lang", None)
        if opt and str(opt.value) in valid:
            return str(opt.value)
    except Exception:
        pass
    return "en"


def get_audio_lang_label(lang_code=None):
    code = str(lang_code or get_audio_lang()).strip().lower()
    return dict(AUDIO_LANG_CHOICES).get(code, "English")

SUB_COLOR_CHOICES = [
    ("#FFFF00", "Yellow"),
    ("#FFFFFF", "White"),
    ("#00E5FF", "Cyan"),
    ("#76FF03", "Green"),
    ("#FFD700", "Gold"),
    ("#FF9100", "Orange"),
    ("#FF4081", "Pink"),
]

SUB_SIZE_CHOICES = [
    ("32", "32 px (Small)"),
    ("36", "36 px"),
    ("40", "40 px"),
    ("42", "42 px (Default)"),
    ("46", "46 px"),
    ("50", "50 px (Large)"),
    ("54", "54 px"),
    ("58", "58 px (XL)"),
    ("62", "62 px (XXL)"),
]

SUB_POS_CHOICES = [
    ("20", "Bottom (20 px)"),
    ("40", "Low (40 px)"),
    ("60", "Normal (60 px)"),
    ("90", "Medium (90 px)"),
    ("120", "High (120 px)"),
    ("160", "Higher (160 px)"),
    ("200", "Very High (200 px)"),
]

SUB_BG_TRANS_CHOICES = [
    (str(v), "0% (Opaque)" if v == 0 else f"{v}%")
    for v in range(0, 100, 10)
]

SUB_OUTLINE_CHOICES = [
    ("0", "Off"),
    ("1", "1 px"),
    ("2", "2 px (Thin)"),
    ("3", "3 px (Medium)"),
    ("4", "4 px (Thick)"),
    ("5", "5 px"),
    ("6", "6 px"),
    ("7", "7 px"),
    ("8", "8 px (Max)"),
]

SUB_OUTLINE_COLOR_CHOICES = [
    ("#000000", "Pitch Black"),
    ("#1F242D", "Charcoal Slate"),
    ("#0B2545", "Deep Navy"),
    ("#4A0E17", "Dark Crimson"),
    ("#0B3B24", "Forest Green"),
    ("#2C1347", "Royal Plum"),
    ("#3B2313", "Dark Espresso"),
    ("#004D5A", "Deep Teal"),
    ("#FFFFFF", "Pure White"),
    ("#FFD600", "Cinema Gold"),
]

STREAM_SERVER_META = {
    "auto":    {"label": "Default (Auto Best)",                  "flag": "auto", "group": "Smart",     "multi_host": False, "lang": "",   "preferred_host": ""},
    "hotstar": {"label": "Hotstar (Multi-Host / Multi-Lang)",    "flag": "us",   "group": "Servers",   "multi_host": True,  "lang": "",   "preferred_host": "qsply"},
    "netflix": {"label": "Netflix (Multi-Host / Multi-Lang)",    "flag": "us",   "group": "Servers",   "multi_host": True,  "lang": "",   "preferred_host": "zetply"},
    "prime":   {"label": "Prime (Multi-Host / Multi-Lang)",      "flag": "us",   "group": "Servers",   "multi_host": True,  "lang": "",   "preferred_host": "orvid"},
    "nxsha":   {"label": "Nxsha (All Hosting Sites)",            "flag": "us",   "group": "Servers",   "multi_host": True,  "lang": "",   "preferred_host": ""},
    "nova":    {"label": "Vidspark — Nova",                      "flag": "au",   "group": "Servers",   "multi_host": False, "lang": "",   "preferred_host": ""},
    "zenith":  {"label": "Vidspark — Zenith",                    "flag": "au",   "group": "Servers",   "multi_host": False, "lang": "",   "preferred_host": ""},
    "raven":   {"label": "Vidspark — Raven",                     "flag": "au",   "group": "Servers",   "multi_host": False, "lang": "",   "preferred_host": ""},
    "comet":   {"label": "Vidspark — Comet",                     "flag": "au",   "group": "Servers",   "multi_host": False, "lang": "",   "preferred_host": ""},
    "vidsrc":  {"label": "VidSrc (Primary)",                     "flag": "us",   "group": "Servers",   "multi_host": False, "lang": "",   "preferred_host": ""},
    "nx_ar":   {"label": "Arabic [Multi-Lang]",                  "flag": "sa",   "group": "Languages", "multi_host": True,  "lang": "ar", "preferred_host": ""},
    "nx_hi":   {"label": "Hindi [Multi-Lang]",                   "flag": "in",   "group": "Languages", "multi_host": True,  "lang": "hi", "preferred_host": ""},
    "nx_es":   {"label": "Spanish [Multi-Lang]",                 "flag": "sp",   "group": "Languages", "multi_host": True,  "lang": "es", "preferred_host": ""},
    "nx_fr":   {"label": "French [Multi-Lang]",                  "flag": "fr",   "group": "Languages", "multi_host": True,  "lang": "fr", "preferred_host": ""},
    "nx_de":   {"label": "German [Multi-Lang]",                  "flag": "de",   "group": "Languages", "multi_host": True,  "lang": "de", "preferred_host": ""},
    "nx_it":   {"label": "Italian [Multi-Lang]",                 "flag": "it",   "group": "Languages", "multi_host": True,  "lang": "it", "preferred_host": ""},
    "nx_tr":   {"label": "Turkish [Multi-Lang]",                 "flag": "tr",   "group": "Languages", "multi_host": True,  "lang": "tr", "preferred_host": ""},
    "nx_ru":   {"label": "Russian [Multi-Lang]",                 "flag": "ru",   "group": "Languages", "multi_host": True,  "lang": "ru", "preferred_host": ""},
}

STREAM_SERVER_CHOICES = [(k, v["label"]) for k, v in STREAM_SERVER_META.items()]

STREAM_HOST_CHOICES = [
    ("auto", "Default (Auto Best)"),
    ("castle", "CastVid"),
    ("nitro", "Nitro [Multi-Lang]"),
    ("icemango", "Icemango"),
    ("awsind", "AwsPly [Multi-Lang]"),
    ("streamflix", "StremFx"),
    ("purstream", "Purstream"),
    ("vixolity", "Vixo"),
    ("mhbox", "Multi-bill [Multi-Lang]"),
]

_SYSTEM_FONTS_CACHE = None
_DETECTED_DISTRO = None


def get_image_distro():
    """Detects the Enigma2 image distro (openatv, openpli, openvix, openbh, egami, etc.)."""
    global _DETECTED_DISTRO
    if _DETECTED_DISTRO is not None:
        return _DETECTED_DISTRO

    distro = ""
    try:
        from Components.SystemInfo import BoxInfo  # type: ignore
        distro = str(BoxInfo.getItem("distro", "") or "").strip().lower()
    except Exception:
        pass

    if not distro:
        try:
            from Components.About import about  # type: ignore
            for fn in ("getImageDistro", "getImageTypeString"):
                if hasattr(about, fn):
                    val = getattr(about, fn)()
                    if val:
                        distro = str(val).strip().lower()
                        break
        except Exception:
            pass

    if not distro and os.path.exists("/etc/issue"):
        try:
            with open("/etc/issue", "r", encoding="utf-8", errors="ignore") as f:
                content = f.read().lower()
                for d in ("openbh", "openvix", "blackhole", "openatv", "egami", "openpli", "pure2", "openhdf", "teamblue", "openspa"):
                    if d in content:
                        distro = d
                        break
        except Exception:
            pass

    if not distro and os.path.exists("/etc/image-version"):
        try:
            with open("/etc/image-version", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    ll = line.lower()
                    if ll.startswith("distro=") or ll.startswith("image="):
                        distro = line.split("=", 1)[1].strip().lower()
                        break
        except Exception:
            pass

    if not distro and os.path.exists("/etc/os-release"):
        try:
            with open("/etc/os-release", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    ll = line.lower()
                    if ll.startswith("id=") or ll.startswith("name="):
                        distro = line.split("=", 1)[1].strip().strip('"').lower()
                        break
        except Exception:
            pass

    _DETECTED_DISTRO = distro or "openatv"
    return _DETECTED_DISTRO


def get_scrollbar_attributes(is_wqhd_mode=None, color=None):
    """Returns Enigma2 skin scrollbar attributes adapted to the detected image type."""
    if is_wqhd_mode is None:
        is_wqhd_mode = is_wqhd()
    if color is None:
        color = get_theme_hex()

    width = 14 if is_wqhd_mode else 10
    radius = 7 if is_wqhd_mode else 5
    border_color = color
    bg_color = "#1A222C"
    border_width = 1

    distro = get_image_distro()
    is_vix_or_bh = any(x in distro for x in ("openvix", "vix", "openbh", "blackhole"))

    has_radius = False
    has_fg_color = False
    has_slider_fg = False
    has_bg_color = False
    has_border_color = False
    has_slider_border = False
    has_border_w = False
    has_slider_border_w = False
    ap = None

    try:
        import skin  # type: ignore
        ap = getattr(skin, "AttributeParser", None)
        if ap:
            has_radius = hasattr(ap, "scrollbarRadius")
            has_fg_color = hasattr(ap, "scrollbarForegroundColor")
            has_slider_fg = hasattr(ap, "scrollbarSliderForegroundColor")
            has_bg_color = hasattr(ap, "scrollbarBackgroundColor")
            has_border_color = hasattr(ap, "scrollbarBorderColor")
            has_slider_border = hasattr(ap, "scrollbarSliderBorderColor")
            has_border_w = hasattr(ap, "scrollbarBorderWidth")
            has_slider_border_w = hasattr(ap, "scrollbarSliderBorderWidth")
    except Exception:
        pass

    if is_vix_or_bh or (ap and not has_radius and has_slider_fg):
        return (
            'scrollbarMode="showOnDemand" '
            f'scrollbarWidth="{width}" '
            f'scrollbarSliderForegroundColor="{color}" '
            f'scrollbarSliderBorderColor="{border_color}" '
            f'scrollbarSliderBorderWidth="{border_width}"'
        )

    attrs = [
        'scrollbarMode="showOnDemand"',
        f'scrollbarWidth="{width}"',
    ]
    if has_radius or ap is None:
        attrs.append(f'scrollbarRadius="{radius}"')
    if has_fg_color or ap is None:
        attrs.append(f'scrollbarForegroundColor="{color}"')
    elif has_slider_fg:
        attrs.append(f'scrollbarSliderForegroundColor="{color}"')
    if has_bg_color or ap is None:
        attrs.append(f'scrollbarBackgroundColor="{bg_color}"')
    if has_border_color or ap is None:
        attrs.append(f'scrollbarBorderColor="{border_color}"')
    elif has_slider_border:
        attrs.append(f'scrollbarSliderBorderColor="{border_color}"')
    if has_border_w or ap is None:
        attrs.append(f'scrollbarBorderWidth="{border_width}"')
    elif has_slider_border_w:
        attrs.append(f'scrollbarSliderBorderWidth="{border_width}"')

    return " ".join(attrs)


def _ttf_supports_arabic(font_path):
    """Lightweight TrueType OS/2 ulUnicodeRange1 bit-13 (Arabic) check without external libs."""
    try:
        with open(font_path, "rb") as f:
            hdr = f.read(12)
            if len(hdr) < 12:
                return False
            num_tables = struct.unpack(">H", hdr[4:6])[0]
            for _ in range(min(num_tables, 64)):
                rec = f.read(16)
                if len(rec) < 16:
                    break
                tag = rec[:4]
                if tag == b"OS/2":
                    offset = struct.unpack(">I", rec[8:12])[0]
                    f.seek(offset + 42)
                    ur1 = struct.unpack(">I", f.read(4))[0]
                    # Bit 13 = Arabic (U+0600-U+06FF)
                    return bool(ur1 & (1 << 13))
    except Exception:
        pass
    return False


def get_available_system_fonts():
    """Scans Enigma2 & plugin font directories, prioritizing Arabic-capable fonts with [AR] tag."""
    global _SYSTEM_FONTS_CACHE
    if _SYSTEM_FONTS_CACHE is not None:
        return list(_SYSTEM_FONTS_CACHE)

    choices = [("Regular", "Default (Regular)")]
    seen_names = {"default (regular)", "regular"}
    font_dirs = [
        "/usr/share/fonts",
        "/usr/share/enigma2/fonts",
        "/usr/share/fonts/truetype",
        "/usr/lib/enigma2/python/Plugins/Extensions/SubsSupportPro/fonts",
        "/usr/lib/enigma2/python/Plugins/Extensions/ArabicSavior/fonts",
    ]
    ar_found = []
    other_found = []
    for fdir in font_dirs:
        if not os.path.isdir(fdir):
            continue
        try:
            for root, _dirs, files in os.walk(fdir):
                for fname in files:
                    if fname.lower().endswith((".ttf", ".otf")):
                        full_path = os.path.join(root, fname)
                        label = os.path.splitext(fname)[0].replace("_", " ").replace("-", " ").strip()
                        key = label.lower()
                        if label and key not in seen_names:
                            seen_names.add(key)
                            if _ttf_supports_arabic(full_path):
                                ar_found.append((full_path, f"{label} [AR]"))
                            else:
                                other_found.append((full_path, label))
        except Exception:
            continue

    ar_found.sort(key=lambda item: item[1].lower())
    other_found.sort(key=lambda item: item[1].lower())
    choices.extend(ar_found)
    choices.extend(other_found)
    _SYSTEM_FONTS_CACHE = choices
    return list(choices)


def get_desktop_resolution():
    try:
        desk = getDesktop(0)
        if desk:
            sz = desk.size()
            return (sz.width(), sz.height())
    except Exception:
        pass
    return (1920, 1080)


def is_wqhd():
    try:
        from Components.config import config
        plugins = getattr(config, "plugins", None)
        if plugins and hasattr(plugins, "LukaConnect"):
            vsembed = getattr(plugins, "LukaConnect", None)
            mode = getattr(vsembed, "resolution_mode", None)
            if mode:
                if mode.value == "wqhd":
                    return True
                elif mode.value == "fhd":
                    return False
    except Exception:
        pass
    w, _ = get_desktop_resolution()
    return w >= 2560


def get_scale_factor():
    return SCALE_FACTOR if is_wqhd() else 1.0


def scale_coord(val):
    if not is_wqhd():
        return int(val)
    return int(round(val * SCALE_FACTOR))


def scale_point(x, y):
    if not is_wqhd():
        return ePoint(x, y) if ePoint else (x, y)
    return ePoint(scale_coord(x), scale_coord(y)) if ePoint else (scale_coord(x), scale_coord(y))


def scale_size(w, h):
    if not is_wqhd():
        return eSize(w, h) if eSize else (w, h)
    return eSize(scale_coord(w), scale_coord(h)) if eSize else (scale_coord(w), scale_coord(h))


def get_theme_name():
    try:
        from Components.config import config
        plugins = getattr(config, "plugins", None)
        if plugins and hasattr(plugins, "LukaConnect"):
            vsembed = getattr(plugins, "LukaConnect", None)
            theme = getattr(vsembed, "theme", None)
            if theme and theme.value in THEME_COLORS:
                return theme.value
    except Exception:
        pass
    return "cyan"


def get_theme_hex():
    name = get_theme_name()
    return THEME_COLORS.get(name, THEME_COLORS["cyan"])["hex"]


def get_theme_rgb():
    name = get_theme_name()
    return THEME_COLORS.get(name, THEME_COLORS["cyan"])["rgb"]


def get_bg_color_name():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "bg_color", None)
        if opt and opt.value in BG_COLORS:
            return opt.value
    except Exception:
        pass
    return "midnight"


def get_bg_palette():
    return BG_COLORS.get(get_bg_color_name(), BG_COLORS["midnight"])


def get_player_type():
    valid = {k for k, _ in PLAYER_TYPE_CHOICES}
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "player_type", None)
        if opt and opt.value in valid:
            return opt.value
    except Exception:
        pass
    return "modern"


def get_infobar_style():
    valid = {k for k, _ in INFOBAR_STYLE_CHOICES}
    try:
        from Components.config import config
        plugins = getattr(config, "plugins", None)
        if plugins and hasattr(plugins, "LukaConnect"):
            cfg = getattr(plugins, "LukaConnect", None)
            style = getattr(cfg, "infobar_style", None)
            if style and style.value in valid:
                return style.value
    except Exception:
        pass
    return "modern"


def get_show_logo():
    try:
        from Components.config import config
        plugins = getattr(config, "plugins", None)
        if plugins and hasattr(plugins, "LukaConnect"):
            cfg = getattr(plugins, "LukaConnect", None)
            opt = getattr(cfg, "show_logo", None)
            if opt is not None:
                return bool(opt.value)
    except Exception:
        pass
    return True


def get_logo_position():
    valid = {k for k, _ in LOGO_POSITION_CHOICES}
    try:
        from Components.config import config
        plugins = getattr(config, "plugins", None)
        if plugins and hasattr(plugins, "LukaConnect"):
            cfg = getattr(plugins, "LukaConnect", None)
            pos = getattr(cfg, "logo_position", None)
            if pos and pos.value in valid:
                return pos.value
    except Exception:
        pass
    return "top_right"


def get_sub_lang():
    valid = {k for k, _ in SUB_LANG_CHOICES}
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_lang", None)
        if opt and opt.value in valid:
            return str(opt.value)
    except Exception:
        pass
    return "ar"


def get_sub_color():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_color", None)
        if opt and opt.value:
            return str(opt.value)
    except Exception:
        pass
    return "#FFFF00"


def get_sub_size():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_size", None)
        if opt and opt.value:
            return int(opt.value)
    except Exception:
        pass
    return 42


def get_sub_pos():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_pos", None)
        if opt and opt.value:
            return int(opt.value)
    except Exception:
        pass
    return 60


def get_sub_font():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_font", None)
        if opt and opt.value:
            return str(opt.value)
    except Exception:
        pass
    return "Regular"


def get_sub_bg():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_bg", None)
        if opt is not None:
            return bool(opt.value)
    except Exception:
        pass
    return False


def get_sub_bg_trans():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_bg_trans", None)
        if opt and opt.value is not None:
            return int(opt.value)
    except Exception:
        pass
    return 40


def get_sub_outline():
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_outline", None)
        if opt and opt.value is not None:
            return int(opt.value)
    except Exception:
        pass
    return 0


def get_sub_outline_color():
    valid = {k for k, _ in SUB_OUTLINE_COLOR_CHOICES}
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "sub_outline_color", None)
        if opt and str(opt.value) in valid:
            return str(opt.value)
    except Exception:
        pass
    return "#000000"


def get_stream_server():
    valid = {k for k, _ in STREAM_SERVER_CHOICES}
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "stream_server", None)
        if opt and str(opt.value) in valid:
            return str(opt.value)
    except Exception:
        pass
    return "auto"


def get_stream_server_label(server_id=None):
    sid = str(server_id or get_stream_server()).strip().lower()
    return dict(STREAM_SERVER_CHOICES).get(sid, "Default (Auto Best)")


def get_stream_host():
    valid = {k for k, _ in STREAM_HOST_CHOICES}
    try:
        from Components.config import config
        cfg = getattr(getattr(config, "plugins", None), "LukaConnect", None)
        opt = getattr(cfg, "stream_host", None)
        if opt and str(opt.value) in valid:
            return str(opt.value)
    except Exception:
        pass
    return "auto"


def get_stream_host_label(host_id=None):
    hid = str(host_id or get_stream_host()).strip().lower()
    return dict(STREAM_HOST_CHOICES).get(hid, "Default (Auto Best)")


def get_effective_stream_target():
    """Returns (server_id, host_id_or_None) honoring configured Stream Server & Hosting Site."""
    srv = get_stream_server()
    hst = get_stream_host()
    eff_host = hst if (hst != "auto" and (srv == "auto" or is_multi_host_server(srv))) else None
    return srv, eff_host


def get_stream_server_meta(server_id=None):
    sid = str(server_id or get_stream_server()).strip().lower()
    return STREAM_SERVER_META.get(sid, STREAM_SERVER_META["auto"])


def get_stream_server_flag(server_id=None):
    return get_stream_server_meta(server_id).get("flag", "auto")


def is_multi_host_server(server_id=None):
    return bool(get_stream_server_meta(server_id).get("multi_host", False))


def resolve_flag_path(code):
    c = str(code or "us").strip().lower()
    alias = {"es": "sp", "uk": "gb", "en": "us", "hi": "in", "ar": "sa"}
    base_dir = os.path.join(os.path.dirname(__file__), "skins", "flags")
    for cand in (c, alias.get(c, ""), "us", "auto"):
        if not cand:
            continue
        p = os.path.join(base_dir, f"{cand}.png")
        if os.path.exists(p):
            return p
    return ""


def _encode_png_pure(width, height, rows_rgba):
    """Encodes 32-bit RGBA scanlines to PNG bytes without external libraries."""
    raw_scanlines = bytearray()
    for row in rows_rgba:
        raw_scanlines.append(0)
        raw_scanlines.extend(row)
    compressed = zlib.compress(bytes(raw_scanlines), 6)

    def chunk(chunk_type, data):
        c = chunk_type + data
        crc = struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
        return struct.pack(">I", len(data)) + c + crc

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png.extend(chunk(b"IHDR", ihdr))
    png.extend(chunk(b"IDAT", compressed))
    png.extend(chunk(b"IEND", b""))
    return bytes(png)


def _parse_hex_rgb(hex_str, default=(21, 23, 34)):
    s = str(hex_str or "").strip().lstrip("#")
    if len(s) == 8:
        s = s[2:]
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except Exception:
            pass
    return default


def get_selection_bg_hex():
    """Returns a high-contrast theme-tinted hex fill for backgroundColorSelected."""
    r, g, b = get_theme_rgb()
    cr, cg, cb = _parse_hex_rgb(get_bg_palette().get("card"), default=(21, 23, 34))
    sr = int(round(r * 0.42 + cr * 0.58))
    sg = int(round(g * 0.42 + cg * 0.58))
    sb = int(round(b * 0.42 + cb * 0.58))
    return f"#{sr:02X}{sg:02X}{sb:02X}"


def ensure_selection_pixmap(width, height):
    """
    Generates a high-contrast opaque 3D selection pixmap matching the active theme:
    - Solid card-colored corners (alpha=255) so no system-skin highlight bleeds through
    - Bold 10px theme accent bar on the left edge
    - Vibrant horizontal gradient fill (54% -> 30% theme blend, alpha=255)
    - Crisp 2px rounded outline in theme color + 1px top highlight sheen
    """
    width = max(16, int(width))
    height = max(12, int(height))
    theme_name = get_theme_name()
    bg_name = get_bg_color_name()
    skin_dir = os.path.join(os.path.dirname(__file__), "skins")
    if not os.path.exists(skin_dir):
        os.makedirs(skin_dir)

    target_path = os.path.join(skin_dir, f"sel2_{width}_{height}_{theme_name}_{bg_name}.png")
    if os.path.exists(target_path) and os.path.getsize(target_path) > 100:
        return target_path.replace("\\", "/")

    r, g, b = get_theme_rgb()
    cr, cg, cb = _parse_hex_rgb(get_bg_palette().get("card"), default=(21, 23, 34))
    radius = 8
    accent_w = 10

    # Attempt PIL first for crisp antialiased rendering
    generated = False
    try:
        from PIL import Image, ImageDraw
        base = Image.new("RGBA", (width, height), (cr, cg, cb, 255))
        grad = Image.new("RGBA", (width, height), (cr, cg, cb, 255))
        draw = ImageDraw.Draw(grad)

        # Vibrant gradient body (54% theme on left tapering to 30% on right)
        for x in range(width):
            ratio = x / float(max(1, width - 1))
            w_theme = 0.54 - 0.24 * ratio
            w_card = 1.0 - w_theme
            fill_r = int(round(r * w_theme + cr * w_card))
            fill_g = int(round(g * w_theme + cg * w_card))
            fill_b = int(round(b * w_theme + cb * w_card))
            draw.line([(x, 0), (x, height - 1)], fill=(fill_r, fill_g, fill_b, 255))
            # Soft 1px inner top highlight sheen
            sheen_r = min(255, fill_r + 32)
            sheen_g = min(255, fill_g + 32)
            sheen_b = min(255, fill_b + 32)
            draw.point((x, 2), fill=(sheen_r, sheen_g, sheen_b, 255))

        mask = Image.new("L", (width, height), 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle([(0, 0), (width - 1, height - 1)], radius=radius, fill=255)
        im = Image.composite(grad, base, mask)

        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(overlay)
        ov_draw.rounded_rectangle([(0, 0), (width - 1, height - 1)], radius=radius, outline=(r, g, b, 255), width=2)
        ov_draw.rounded_rectangle([(0, 0), (accent_w, height - 1)], radius=radius, fill=(r, g, b, 255))
        ov_draw.rectangle([(radius, 0), (accent_w, height - 1)], fill=(r, g, b, 255))

        final_im = Image.alpha_composite(im, overlay)
        final_im.save(target_path, "PNG")
        generated = True
    except Exception:
        pass

    # Pure Python fallback
    if not generated:
        try:
            rows = []
            r_sq = (radius - 1) ** 2 if radius > 0 else 0
            for y in range(height):
                row = bytearray()
                for x in range(width):
                    in_corner = False
                    if x < radius and y < radius:
                        if (radius - 1 - x) ** 2 + (radius - 1 - y) ** 2 > r_sq:
                            in_corner = True
                    elif x >= width - radius and y < radius:
                        if (x - (width - radius)) ** 2 + (radius - 1 - y) ** 2 > r_sq:
                            in_corner = True
                    elif x < radius and y >= height - radius:
                        if (radius - 1 - x) ** 2 + (y - (height - radius)) ** 2 > r_sq:
                            in_corner = True
                    elif x >= width - radius and y >= height - radius:
                        if (x - (width - radius)) ** 2 + (y - (height - radius)) ** 2 > r_sq:
                            in_corner = True

                    if in_corner:
                        row.extend([cr, cg, cb, 255])
                    elif x < accent_w:
                        row.extend([r, g, b, 255])
                    elif x <= 1 or x >= width - 2 or y <= 1 or y >= height - 2:
                        row.extend([r, g, b, 255])
                    else:
                        ratio = x / float(max(1, width - 1))
                        w_theme = 0.54 - 0.24 * ratio
                        w_card = 1.0 - w_theme
                        fill_r = int(round(r * w_theme + cr * w_card))
                        fill_g = int(round(g * w_theme + cg * w_card))
                        fill_b = int(round(b * w_theme + cb * w_card))
                        if y == 2:
                            fill_r = min(255, fill_r + 32)
                            fill_g = min(255, fill_g + 32)
                            fill_b = min(255, fill_b + 32)
                        row.extend([fill_r, fill_g, fill_b, 255])
                rows.append(row)

            png_bytes = _encode_png_pure(width, height, rows)
            with open(target_path, "wb") as f:
                f.write(png_bytes)
        except Exception as e:
            print("[LukaConnect] Failed creating selection pixmap:", e)

    return target_path.replace("\\", "/")


def ensure_glass_panel_pixmap(width, height, radius=20):
    """
    Generates a cached 32-bit RGBA frosted-glass rounded panel PNG for Enigma2
    (transparent corners alpha=0, semi-transparent tinted gradient interior alpha=165..142,
    delicate white frosted border alpha=58, soft top inner sheen) so <ePixmap alphatest="blend">
    composites cleanly over full-screen backdrops without punching holes to live TV.
    """
    width = max(8, int(width))
    height = max(8, int(height))
    radius = max(0, min(int(radius), width // 2, height // 2))
    theme_name = get_theme_name()
    bg_name = get_bg_color_name()
    skin_dir = os.path.join(os.path.dirname(__file__), "skins")
    if not os.path.exists(skin_dir):
        os.makedirs(skin_dir)

    target_path = os.path.join(
        skin_dir, f"glass_{width}_{height}_{radius}_{theme_name}_{bg_name}.png"
    )
    if os.path.exists(target_path) and os.path.getsize(target_path) > 100:
        return target_path.replace("\\", "/")

    r, g, b = get_theme_rgb()
    cr, cg, cb = _parse_hex_rgb(get_bg_palette().get("card"), default=(21, 23, 34))

    generated = False
    try:
        from PIL import Image, ImageDraw
        grad = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(grad)
        for y in range(height):
            t = y / float(max(1, height - 1))
            alpha = int(round(165 - 23 * t))
            if y <= 2:
                # Subtle frosted top sheen mixing card tint slightly toward theme/white
                fr = int(cr * 0.84 + r * 0.08 + 255 * 0.08)
                fg = int(cg * 0.84 + g * 0.08 + 255 * 0.08)
                fb = int(cb * 0.84 + b * 0.08 + 255 * 0.08)
            else:
                fr = int(cr * 0.94 + r * 0.06 * (1.0 - t))
                fg = int(cg * 0.94 + g * 0.06 * (1.0 - t))
                fb = int(cb * 0.94 + b * 0.06 * (1.0 - t))
            draw.line([(0, y), (width - 1, y)], fill=(fr, fg, fb, alpha))

        mask = Image.new("L", (width, height), 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle([(0, 0), (width - 1, height - 1)], radius=radius, fill=255)
        empty = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        panel = Image.composite(grad, empty, mask)

        border = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(border)
        b_draw.rounded_rectangle(
            [(0, 0), (width - 1, height - 1)],
            radius=radius,
            outline=(255, 255, 255, 58),
            width=1,
        )
        final_im = Image.alpha_composite(panel, border)
        final_im.save(target_path, "PNG")
        generated = True
    except Exception:
        pass

    if not generated:
        try:
            rows = []
            r_sq = (radius - 1) ** 2 if radius > 0 else 0
            for y in range(height):
                t = y / float(max(1, height - 1))
                fill_alpha = int(round(165 - 23 * t))
                fr = int(cr * 0.94 + r * 0.06 * (1.0 - t))
                fg = int(cg * 0.94 + g * 0.06 * (1.0 - t))
                fb = int(cb * 0.94 + b * 0.06 * (1.0 - t))
                if y <= 1:
                    fr = int(cr * 0.84 + r * 0.08 + 255 * 0.08)
                    fg = int(cg * 0.84 + g * 0.08 + 255 * 0.08)
                    fb = int(cb * 0.84 + b * 0.08 + 255 * 0.08)
                row = bytearray()
                for x in range(width):
                    dx = 0
                    dy = 0
                    if radius > 0:
                        if x < radius and y < radius:
                            dx = radius - 1 - x
                            dy = radius - 1 - y
                        elif x >= width - radius and y < radius:
                            dx = x - (width - radius)
                            dy = radius - 1 - y
                        elif x < radius and y >= height - radius:
                            dx = radius - 1 - x
                            dy = y - (height - radius)
                        elif x >= width - radius and y >= height - radius:
                            dx = x - (width - radius)
                            dy = y - (height - radius)
                    dist_sq = dx * dx + dy * dy
                    if dist_sq > r_sq:
                        row.extend([0, 0, 0, 0])
                    elif x == 0 or x == width - 1 or y == 0 or y == height - 1 or (radius > 0 and dist_sq >= (radius - 2) ** 2 and (dx > 0 or dy > 0)):
                        # Frosted 1px white border
                        row.extend([255, 255, 255, 58])
                    else:
                        row.extend([fr, fg, fb, fill_alpha])
                rows.append(row)

            png_bytes = _encode_png_pure(width, height, rows)
            with open(target_path, "wb") as f:
                f.write(png_bytes)
        except Exception as e:
            print("[LukaConnect] Failed creating glass panel pixmap:", e)

    return target_path.replace("\\", "/")


def get_plugin_icon():
    """Returns the appropriate plugin icon filename for the active screen resolution."""
    base_dir = os.path.dirname(__file__)
    if is_wqhd() and os.path.exists(os.path.join(base_dir, "icon_wqhd.png")):
        return "icon_wqhd.png"
    if os.path.exists(os.path.join(base_dir, "icon_fhd.png")):
        return "icon_fhd.png"
    return "icon_wqhd.png"


def _scale_val(val_str, factor=SCALE_FACTOR):
    try:
        return str(int(round(float(val_str) * factor)))
    except ValueError:
        return val_str


def _scale_comma_values(val_str, factor=SCALE_FACTOR):
    res = []
    for p in val_str.split(","):
        p_strip = p.strip()
        if p_strip.lstrip("-").isdigit():
            res.append(str(int(round(int(p_strip) * factor))))
        else:
            res.append(p_strip)
    return ",".join(res)


def _scale_font_spec(font_str, factor=SCALE_FACTOR):
    parts = font_str.split(";")
    if len(parts) >= 2:
        new_parts = [parts[0]]
        for part in parts[1:]:
            p_strip = part.strip()
            if p_strip.isdigit():
                scaled = int(round(int(p_strip) * factor))
                new_parts.append((" " if part.startswith(" ") else "") + str(scaled))
            else:
                new_parts.append(part)
        return ";".join(new_parts)
    return font_str


def convert_xml_to_wqhd(xml_content, factor=SCALE_FACTOR):
    """Scales an FHD (1920x1080) Enigma2 skin XML to WQHD (2560x1440)."""
    if not xml_content:
        return ""

    for attr in ("position", "size", "offset", "padding", "textPadding", "textOffset", "itemSpacing"):
        pattern = re.compile(r"\b(" + attr + r')=(["\'])([^"\']+)\2')
        xml_content = pattern.sub(
            lambda m: f"{m.group(1)}={m.group(2)}{_scale_comma_values(m.group(3), factor)}{m.group(2)}",
            xml_content,
        )

    xml_content = re.sub(r'\bxres=["\']1920["\']', 'xres="2560"', xml_content)
    xml_content = re.sub(r'\byres=["\']1080["\']', 'yres="1440"', xml_content)
    xml_content = re.sub(r'\bresolution=["\']1920,\s*1080["\']', 'resolution="2560,1440"', xml_content)

    font_pattern = re.compile(r'\b([a-zA-Z0-9_]*[Ff]ont\d*|fonts)=(["\'])([^"\']+)\2')

    def _repl_font(m):
        val = m.group(3)
        if "," in val and ";" in val:
            scaled = ",".join(_scale_font_spec(f, factor) for f in val.split(","))
        else:
            scaled = _scale_font_spec(val, factor)
        return f"{m.group(1)}={m.group(2)}{scaled}{m.group(2)}"

    xml_content = font_pattern.sub(_repl_font, xml_content)

    for attr in (
        "cornerRadius", "itemCornerRadius", "itemCornerRadiusSelected",
        "scrollbarRadius", "height", "itemHeight", "scrollbarWidth", "scrollbarBorderWidth",
    ):
        pattern = re.compile(r"\b(" + attr + r')=(["\'])(\d+)\2')
        xml_content = pattern.sub(
            lambda m: f"{m.group(1)}={m.group(2)}{_scale_val(m.group(3), factor)}{m.group(2)}",
            xml_content,
        )

    return xml_content


def get_adapted_skin(skin_xml):
    """Replaces theme colors, background palette, paths, dynamic selection pixmaps, scrollbars, and scales FHD -> WQHD."""
    theme_color = get_theme_hex()
    bg_pal = get_bg_palette()
    skin_dir = os.path.join(os.path.dirname(__file__), "skins").replace("\\", "/")
    wqhd = is_wqhd()

    adapted = skin_xml.replace("{theme_hex}", theme_color)
    adapted = adapted.replace("/usr/lib/enigma2/python/Plugins/Extensions/LukaConnect/skins", "{skin_dir}")
    adapted = adapted.replace("{skin_dir}", skin_dir)
    adapted = adapted.replace("{version}", PLUGIN_VERSION)

    # Apply configured full background palette cleanly across all screens
    if get_bg_color_name() != "midnight":
        adapted = adapted.replace("#10121A", bg_pal["bg"]).replace("#10121a", bg_pal["bg"])
        adapted = adapted.replace("#151722", bg_pal["card"]).replace("#151722".lower(), bg_pal["card"])
        adapted = adapted.replace("#181D26", bg_pal["header"]).replace("#181d26", bg_pal["header"])

    # Replace dynamic selection pixmaps {sel_WIDTH_HEIGHT} scaled for active resolution
    def _sel_repl(m):
        w = scale_coord(int(m.group(1)))
        h = scale_coord(int(m.group(2)))
        return ensure_selection_pixmap(w, h)

    adapted = re.sub(r'\{sel_(\d+)_(\d+)\}', _sel_repl, adapted)

    # Replace dynamic frosted glass panel pixmaps {glass_WIDTH_HEIGHT[_RADIUS]}
    def _glass_repl(m):
        w = scale_coord(int(m.group(1)))
        h = scale_coord(int(m.group(2)))
        rad = scale_coord(int(m.group(3))) if m.group(3) else scale_coord(20)
        return ensure_glass_panel_pixmap(w, h, rad)

    adapted = re.sub(r'\{glass_(\d+)_(\d+)(?:_(\d+))?\}', _glass_repl, adapted)

    # Ensure every selectionPixmap list uses a visible theme-tinted backgroundColorSelected
    # so the underlying Enigma2 system skin highlight never bleeds around or washes out rows.
    sel_bg = get_selection_bg_hex()

    def _inject_sel_bg(m):
        tag = m.group(0)
        if "backgroundColorSelected=" in tag:
            return tag
        return tag.replace("selectionPixmap=", f'backgroundColorSelected="{sel_bg}" selectionPixmap=')

    adapted = re.sub(r'<widget\b[^>]*selectionPixmap=[^>]*/>', _inject_sel_bg, adapted)

    if wqhd:
        adapted = convert_xml_to_wqhd(adapted)

    # Insert image-aware scrollbar attributes after WQHD conversion so width/radius are not double-scaled
    adapted = adapted.replace("{scrollbar_attrs}", get_scrollbar_attributes(is_wqhd_mode=wqhd, color=theme_color))
    return adapted

