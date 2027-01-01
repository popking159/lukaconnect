# -*- coding: utf-8 -*-
"""
player.py - Modern Video Player for LukaConnect with LukaTV styling,
Dynamic Infobar, 3D Badges, Quality Switching, and Subtitle Overlay.
"""

import os
import re
import threading
import time
import urllib.request
import urllib.parse
import zlib
from enigma import (  # type: ignore
    eListboxPythonMultiContent,
    ePicLoad,
    ePoint,
    eServiceReference,
    eTimer,
    gFont,
    iPlayableService,
    iServiceInformation,
    loadPNG,
    RT_HALIGN_LEFT,
    RT_HALIGN_RIGHT,
    RT_VALIGN_CENTER,
)
try:
    from enigma import BT_KEEP_ASPECT_RATIO, BT_SCALE  # type: ignore
except ImportError:
    BT_SCALE = 1
    BT_KEEP_ASPECT_RATIO = 2
from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.MenuList import MenuList
from Components.Pixmap import Pixmap
from Components.ProgressBar import ProgressBar
from Components.ServiceEventTracker import ServiceEventTracker
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen

try:
    from Plugins.Extensions.SubsSupportPro.subtitles import (
        E2SubsSeeker,
        SubsProSearch,
        initSubsProSettings,
    )
    SUBSSUPPORTPRO_INSTALLED = True
except ImportError:
    SUBSSUPPORTPRO_INSTALLED = False

from .hls_proxy import LocalHLSProxy
from .image_cache import download_image_async
from .logger import log_info, log_warn
from .res_utils import (
    STREAM_SERVER_CHOICES,
    SUB_BG_TRANS_CHOICES,
    SUB_COLOR_CHOICES,
    SUB_LANG_CHOICES,
    SUB_OUTLINE_CHOICES,
    SUB_OUTLINE_COLOR_CHOICES,
    SUB_POS_CHOICES,
    SUB_SIZE_CHOICES,
    audio_lang_matches,
    get_adapted_skin,
    get_audio_lang,
    get_available_system_fonts,
    get_effective_stream_target,
    get_infobar_style,
    get_logo_position,
    get_show_logo,
    get_stream_server_flag,
    get_stream_server_label,
    get_stream_server_meta,
    get_sub_bg,
    get_sub_bg_trans,
    get_sub_color,
    get_sub_font,
    get_sub_lang,
    get_sub_outline,
    get_sub_outline_color,
    get_sub_pos,
    get_sub_size,
    get_theme_hex,
    is_multi_host_server,
    resolve_flag_path,
    scale_coord,
    scale_point,
    scale_size,
)

try:
    from enigma import addFont  # type: ignore
except ImportError:
    addFont = None

try:
    from skin import parseColor  # type: ignore
except ImportError:
    parseColor = None

_REGISTERED_SUB_FONTS = {}

# Codec dictionary
CODEC_DATA = {
    -1: 'N/A', 0: 'MPEG2', 1: 'AVC/H.264', 2: 'H263', 3: 'VC1', 4: 'MPEG4-VC',
    5: 'VC1-SM', 6: 'MPEG1', 7: 'HEVC/H.265', 8: 'VP8', 9: 'VP9', 10: 'XVID', 21: 'SPARK'
}

SKIN_DIR = os.path.join(os.path.dirname(__file__), "skins")
FLAGS_DIR = os.path.join(SKIN_DIR, "flags")
ICONS_DIR = os.path.join(SKIN_DIR, "icons")
_FLAG_PIXMAP_CACHE = {}
_COUNTRY_FLAG_CACHE = {}
_ICON_PIXMAP_CACHE = {}

_LANG_NORMALIZE_MAP = {
    "ar": "ar", "ara": "ar", "arabic": "ar",
    "en": "en", "eng": "en", "english": "en",
    "de": "de", "ger": "de", "deu": "de", "german": "de",
    "fr": "fr", "fre": "fr", "fra": "fr", "french": "fr",
    "it": "it", "ita": "it", "italian": "it",
    "sp": "sp", "es": "sp", "spa": "sp", "spanish": "sp",
    "tr": "tr", "tur": "tr", "turkish": "tr",
    "sq": "sq", "al": "sq", "alb": "sq", "sqi": "sq", "albanian": "sq",
    "sr": "sr", "rs": "sr", "scc": "sr", "srp": "sr", "serbian": "sr",
    "hr": "hr", "hrv": "hr", "scr": "hr", "croatian": "hr",
    "el": "el", "gr": "el", "ell": "el", "gre": "el", "greek": "el",
    "ro": "ro", "rum": "ro", "ron": "ro", "romanian": "ro", "romana": "ro", "română": "ro",
    "bg": "bg", "bul": "bg", "bulgarian": "bg", "български": "bg",
    "pt": "pt", "por": "pt", "pob": "pt", "pb": "pt", "portuguese": "pt", "portugues": "pt", "português": "pt",
}


def normalize_sub_lang(raw_lang):
    if not raw_lang:
        return ""
    key = str(raw_lang).strip().lower()
    if key in _LANG_NORMALIZE_MAP:
        return _LANG_NORMALIZE_MAP[key]
    for prefix in ("ar", "en", "de", "fr", "it", "sp", "es", "tr", "sq", "al", "sr", "hr", "el", "gr", "ro", "rum", "ron", "bg", "bul", "pt", "por", "pob"):
        if key.startswith(prefix):
            return _LANG_NORMALIZE_MAP[prefix]
    return key


def get_flag_pixmap(lang_code):
    code = normalize_sub_lang(lang_code)
    if not code:
        return None
    if code in _FLAG_PIXMAP_CACHE:
        return _FLAG_PIXMAP_CACHE[code]
    candidates = [
        os.path.join(FLAGS_DIR, f"{code}.png"),
    ]
    ssp_flags = "/usr/lib/enigma2/python/Plugins/Extensions/SubsSupportPro/img/countries"
    ssp_map = {
        "ar": "ar.png", "en": "en_UK.png", "de": "de.png", "fr": "fr.png",
        "it": "it.png", "sp": "es.png", "tr": "tr.png", "sq": "al.png",
        "sr": "rs.png", "hr": "hr.png", "el": "gr.png", "ro": "ro.png", "bg": "bg.png", "pt": "pt.png",
    }
    if code in ssp_map:
        candidates.append(os.path.join(ssp_flags, ssp_map[code]))
    pix = None
    for path in candidates:
        if os.path.exists(path):
            try:
                pix = loadPNG(path)
                if pix:
                    break
            except Exception:
                pass
    _FLAG_PIXMAP_CACHE[code] = pix
    return pix


def get_country_flag_pixmap(country_code):
    code = str(country_code or "us").strip().lower()
    if code in _COUNTRY_FLAG_CACHE:
        return _COUNTRY_FLAG_CACHE[code]
    path = resolve_flag_path(code)
    pix = None
    if path and os.path.exists(path):
        try:
            pix = loadPNG(path)
        except Exception:
            pix = None
    _COUNTRY_FLAG_CACHE[code] = pix
    return pix


def get_icon_pixmap(filename):
    if not filename:
        return None
    if filename in _ICON_PIXMAP_CACHE:
        return _ICON_PIXMAP_CACHE[filename]
    candidates = [os.path.join(ICONS_DIR, filename)]
    if filename == "subssupportpro.png":
        candidates.append("/usr/lib/enigma2/python/Plugins/Extensions/SubsSupportPro/img/ss_dwn_FHD.png")
    pix = None
    for path in candidates:
        if os.path.exists(path):
            try:
                pix = loadPNG(path)
                if pix:
                    break
            except Exception:
                pass
    _ICON_PIXMAP_CACHE[filename] = pix
    return pix


def get_quality_icon_filename(variant):
    """Maps a quality variant dict to its badge PNG (AUTO, 4K, FHD, HD, SD)."""
    if not isinstance(variant, dict):
        return "quality_auto.png"
    res = str(variant.get("resolution") or "").lower()
    lbl = str(variant.get("label") or "").lower()
    combined = f"{res} {lbl}"
    if "auto" in combined or "adaptive" in combined:
        return "quality_auto.png"
    if "2160" in combined or "4k" in combined or "uhd" in combined or "3840" in combined:
        return "quality_4k.png"
    if "1080" in combined or "fhd" in combined or "1920" in combined:
        return "quality_fhd.png"
    if "720" in combined or "1280" in combined or re.search(r"\bhd\b", combined):
        return "quality_hd.png"
    return "quality_sd.png"


def build_quality_entry(text, variant, is_active=False, item_width=700, item_height=54):
    res = [variant]
    fg = 0x00E5FF if is_active else 0xFFFFFF
    icon_pix = get_icon_pixmap(get_quality_icon_filename(variant))
    text_x = 15
    if icon_pix is not None:
        icon_w = 68
        icon_h = 28
        icon_y = max(0, (item_height - icon_h) // 2)
        res.append((
            eListboxPythonMultiContent.TYPE_PIXMAP_ALPHABLEND,
            scale_coord(15), scale_coord(icon_y), scale_coord(icon_w), scale_coord(icon_h),
            icon_pix,
            None,
            None,
            BT_SCALE | BT_KEEP_ASPECT_RATIO,
        ))
        text_x = 96
        prefix = "●  " if is_active else ""
    else:
        prefix = "[*]  " if is_active else "[ ]  "

    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(text_x), 0, scale_coord(item_width - text_x), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        prefix + str(text),
        fg,
        0x00E5FF
    ))
    return res


def build_subtitle_entry(text, data, lang_code=None, icon_file=None, is_active=False, item_width=910, item_height=52):
    res = [data]
    fg = 0x00E5FF if is_active else 0xFFFFFF
    pix = get_icon_pixmap(icon_file) if icon_file else (get_flag_pixmap(lang_code) if lang_code else None)
    text_x = 15
    if pix is not None:
        icon_w = 56 if icon_file else 52
        icon_h = 28 if icon_file else 26
        icon_y = max(0, (item_height - icon_h) // 2)
        res.append((
            eListboxPythonMultiContent.TYPE_PIXMAP_ALPHABLEND,
            scale_coord(15), scale_coord(icon_y), scale_coord(icon_w), scale_coord(icon_h),
            pix,
            None,
            None,
            BT_SCALE | BT_KEEP_ASPECT_RATIO,
        ))
        text_x = 84
        prefix = "●  " if is_active else ""
    else:
        prefix = "[*]  " if is_active else "[ ]  "

    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(text_x), 0, scale_coord(item_width - text_x), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        prefix + str(text),
        fg,
        0x00E5FF
    ))
    return res


def build_dialog_entry(text, data, is_active=False, item_width=640, item_height=50):
    res = [data]
    prefix = "[*]  " if is_active else "[ ]  "
    fg = 0x00E5FF if is_active else 0xFFFFFF
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(15), 0, scale_coord(item_width), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        prefix + str(text),
        fg,
        0x00E5FF
    ))
    return res


def extract_prefetched_playlists(stream_data):
    """Builds a {url: m3u8_text} map from pre-fetched and synthetic variant playlists."""
    prefetched = {}
    if isinstance(stream_data, dict):
        master_u = stream_data.get("master_url")
        master_m3u8 = stream_data.get("master_m3u8")
        if master_u and master_m3u8:
            prefetched[master_u] = master_m3u8
        for var in (stream_data.get("variants") or []):
            if isinstance(var, dict) and var.get("play_url") and var.get("synthetic_m3u8"):
                prefetched[var["play_url"]] = var["synthetic_m3u8"]
    return prefetched


def auto_select_preferred_audio(service, preferred_lang):
    """
    Checks embedded audio tracks on an active Enigma2 service and selects the
    first track matching preferred_lang. Returns True once tracks are inspected
    (or if preferred_lang == 'auto'), False if audio tracks are not yet ready.
    """
    pref = str(preferred_lang or "").strip().lower()
    if not pref or pref == "auto":
        return True
    if not service:
        return False
    audio = service.audioTracks()
    if not audio:
        return False
    count = audio.getNumberOfTracks()
    if count <= 0:
        return False
    if count == 1:
        return True
    cur_idx = audio.getCurrentTrack()
    for idx in range(count):
        info = audio.getTrackInfo(idx)
        if not info:
            continue
        lang = ""
        desc = ""
        try:
            lang = info.getLanguage() or ""
        except Exception:
            pass
        try:
            desc = info.getDescription() or ""
        except Exception:
            pass
        if audio_lang_matches(pref, lang, desc):
            if idx != cur_idx:
                try:
                    audio.selectTrack(idx)
                    log_info("[LukaConnect] Auto-selected audio track #%d (%s / %s) for '%s'", idx, lang, desc, pref)
                except Exception:
                    pass
            return True
    return True


def load_stream_logo_async(stream_data, on_logo_path, is_stopping_fn=None):
    """Loads cached/TMDb clearlogo asynchronously and delivers local path on main thread."""
    if not isinstance(stream_data, dict) or not on_logo_path:
        return
    logo_url = stream_data.get("logo")
    if logo_url:
        download_image_async(logo_url, on_logo_path)
        return

    media_id = stream_data.get("media_id") or stream_data.get("imdb_id")
    if not media_id:
        return
    media_type = stream_data.get("media_type", "movie")

    def _worker():
        if is_stopping_fn and is_stopping_fn():
            return
        try:
            from .tmdb_imdb import get_tmdb_logo_url
            url = get_tmdb_logo_url(media_id, media_type)
        except Exception:
            url = ""
        if not url or (is_stopping_fn and is_stopping_fn()):
            return
        stream_data["logo"] = url
        try:
            from twisted.internet import reactor  # type: ignore
            reactor.callFromThread(download_image_async, url, on_logo_path)
        except Exception:
            download_image_async(url, on_logo_path)

    threading.Thread(target=_worker, daemon=True).start()


class LukaConnectQualityDialog(Screen):
    """Modern modal dialog for selecting stream quality / resolution to Stream or Download."""
    skin = """
    <screen name="LukaConnectQualityDialog" position="center,center" size="860,470" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="860,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="860,58" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,15" size="800,38" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />
        <widget name="list" position="30,80" size="800,270" selectionPixmap="{sel_800_54}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="40,388" size="240,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="40,432" size="240,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="40,388" size="240,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="310,388" size="240,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="310,432" size="240,6" backgroundColor="#1E88E5" cornerRadius="3" zPosition="2" />
        <widget name="key_blue" position="310,388" size="240,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="580,388" size="240,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="580,432" size="240,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="580,388" size="240,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, variants, current_url, allow_download=True):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.variants = variants
        self.current_url = current_url
        self.allow_download = allow_download

        self["header"] = Label("Select Video Quality — Stream or Download")
        self["key_green"] = Label("OK / Green: Stream")
        self["key_blue"] = Label("Blue: Download" if allow_download else "")
        self["key_red"] = Label("Cancel")

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(24)))
        self["list"].l.setItemHeight(scale_coord(54))

        menu_items = []
        active_idx = 0
        for idx, v in enumerate(self.variants):
            is_active = (v.get("url") == self.current_url)
            if is_active:
                active_idx = idx
            menu_items.append(build_quality_entry(v.get("label", "Stream"), v, is_active, item_width=770, item_height=54))

        self["list"].setList(menu_items)
        if active_idx > 0:
            try:
                self["list"].moveToIndex(active_idx)
            except Exception:
                pass

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.apply_selection,
            "green": self.apply_selection,
            "blue": self.apply_download,
            "cancel": self.close_dialog,
            "red": self.close_dialog
        }, -1)

    def apply_selection(self):
        sel = self["list"].getCurrent()
        if sel and len(sel) > 0:
            self.close(("stream", sel[0]))
        else:
            self.close(None)

    def apply_download(self):
        if not self.allow_download:
            return
        sel = self["list"].getCurrent()
        if sel and len(sel) > 0:
            self.close(("download", sel[0]))
        else:
            self.close(None)

    def close_dialog(self):
        self.close(None)


def build_server_entry(server_id, label, flag_code="us", multi_host=False, is_active=False, item_width=860, item_height=54):
    res = [server_id]
    pix = get_country_flag_pixmap(flag_code)
    text_x = 16
    if pix is not None:
        icon_w = 36
        icon_h = 24
        icon_y = max(0, (item_height - icon_h) // 2)
        res.append((
            eListboxPythonMultiContent.TYPE_PIXMAP_ALPHABLEND,
            scale_coord(16), scale_coord(icon_y), scale_coord(icon_w), scale_coord(icon_h),
            pix,
            None,
            None,
            BT_SCALE | BT_KEEP_ASPECT_RATIO,
        ))
        text_x = 68

    prefix = "●  " if is_active else ""
    tags = []
    if multi_host:
        tags.append("[Multi-Host]")
    if is_active:
        tags.append("[Active]")
    suffix = ("  " + " ".join(tags)) if tags else ""
    fg = 0x76FF03 if is_active else 0xFFFFFF
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(text_x), 0, scale_coord(item_width - text_x), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        prefix + str(label) + suffix,
        fg,
        0x00E5FF,
    ))
    return res


class LukaConnectServerDialog(Screen):
    """Country-flag modal dialog for selecting streaming server or browsing multi-host sites."""
    skin = """
    <screen name="LukaConnectServerDialog" position="center,center" size="940,630" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="940,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="940,58" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,15" size="880,38" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />
        <widget name="list" position="30,80" size="880,432" selectionPixmap="{sel_880_54}" {scrollbar_attrs} transparent="1" zPosition="2" />
        <widget name="hint" position="30,518" size="880,26" font="Regular;18" foregroundColor="#9AA4B2" transparent="1" halign="center" valign="center" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="40,554" size="260,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="40,598" size="260,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="40,554" size="260,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="340,554" size="260,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="340,598" size="260,6" backgroundColor="#1E88E5" cornerRadius="3" zPosition="2" />
        <widget name="key_blue" position="340,554" size="260,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="640,554" size="260,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="640,598" size="260,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="640,554" size="260,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, current_server_id="auto", allow_auto=True, allow_host_browse=True):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.current_server_id = str(current_server_id or "auto").strip().lower()
        self.allow_host_browse = allow_host_browse

        self["header"] = Label("Select Stream Server (Country & Language)")
        self["hint"] = Label(
            "OK: Select / Scan Hosts   |   GREEN: Quick Play Server   |   BLUE: Browse Hosting Sites"
            if allow_host_browse else "OK / Green: Select Server   |   RED / EXIT: Cancel"
        )
        self["key_green"] = Label("Green: Quick Play" if allow_host_browse else "OK / Green: Select")
        self["key_blue"] = Label("Blue: Hosting Sites" if allow_host_browse else "")
        self["key_red"] = Label("Cancel")

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(23)))
        self["list"].l.setItemHeight(scale_coord(54))

        choices = STREAM_SERVER_CHOICES if allow_auto else [c for c in STREAM_SERVER_CHOICES if c[0] != "auto"]
        menu_items = []
        active_idx = 0
        for idx, (srv_id, srv_label) in enumerate(choices):
            is_active = (srv_id == self.current_server_id)
            if is_active:
                active_idx = idx
            meta = get_stream_server_meta(srv_id)
            menu_items.append(build_server_entry(
                srv_id,
                srv_label,
                flag_code=meta.get("flag", "us"),
                multi_host=bool(meta.get("multi_host", False)),
                is_active=is_active,
                item_width=860,
                item_height=54,
            ))

        self["list"].setList(menu_items)
        if active_idx > 0:
            try:
                self["list"].moveToIndex(active_idx)
            except Exception:
                pass

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.apply_selection,
            "green": self.play_direct,
            "blue": self.browse_hosts,
            "cancel": self.close_dialog,
            "red": self.close_dialog,
        }, -1)

    def apply_selection(self):
        sel = self["list"].getCurrent()
        if not sel or len(sel) == 0:
            self.close(None)
            return
        srv_id = sel[0]
        if self.allow_host_browse and is_multi_host_server(srv_id):
            self.close(("browse_hosts", srv_id))
            return
        self.close(srv_id)

    def play_direct(self):
        sel = self["list"].getCurrent()
        if sel and len(sel) > 0:
            self.close(sel[0])
        else:
            self.close(None)

    def browse_hosts(self):
        if not self.allow_host_browse:
            return
        sel = self["list"].getCurrent()
        srv_id = sel[0] if (sel and len(sel) > 0) else self.current_server_id
        self.close(("browse_hosts", srv_id))

    def close_dialog(self):
        self.close(None)


def build_host_entry(host_entry, is_active=False, item_width=860, item_height=54):
    res = [host_entry]
    pix = get_country_flag_pixmap(host_entry.get("country", "us"))
    text_x = 16
    if pix is not None:
        icon_w = 36
        icon_h = 24
        icon_y = max(0, (item_height - icon_h) // 2)
        res.append((
            eListboxPythonMultiContent.TYPE_PIXMAP_ALPHABLEND,
            scale_coord(16), scale_coord(icon_y), scale_coord(icon_w), scale_coord(icon_h),
            pix,
            None,
            None,
            BT_SCALE | BT_KEEP_ASPECT_RATIO,
        ))
        text_x = 68

    name = host_entry.get("name") or host_entry.get("id") or "Host"
    if host_entry.get("_auto"):
        badge = ""
        fg = 0x00E5FF
        prefix = ""
    else:
        count = len(host_entry.get("sources") or [])
        qual = host_entry.get("quality") or "HD"
        prefix = "●  " if is_active else ""
        badge = f"  ({count} streams • {qual})"
        if is_active:
            badge += "  [Active]"
        fg = 0x76FF03 if is_active else 0xFFFFFF
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(text_x), 0, scale_coord(item_width - text_x), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        prefix + str(name) + badge,
        fg,
        0x00E5FF,
    ))
    return res


class LukaConnectHostDialog(Screen):
    """Scans and lists ready hosting sites (CastVid, Nitro, AwsPly, Icemango, etc.) with live animation."""
    skin = """
    <screen name="LukaConnectHostDialog" position="center,center" size="940,610" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="940,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="940,58" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,15" size="880,38" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />
        <widget name="status" position="30,68" size="880,28" font="Regular;20" foregroundColor="#B0B8C8" transparent="1" halign="left" valign="center" zPosition="2" />
        <widget name="list" position="30,114" size="880,378" selectionPixmap="{sel_880_54}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Animated Scanning Overlay Card -->
        <widget name="scan_panel" position="70,150" size="800,290" backgroundColor="#10131A" transparent="0" cornerRadius="16" zPosition="4" />
        <widget name="scan_title" position="100,178" size="740,42" font="Regular;26" foregroundColor="#FFFFFF" transparent="1" halign="center" valign="center" zPosition="5" />
        <widget name="scan_track" position="120,242" size="700,12" backgroundColor="#1A222C" transparent="0" cornerRadius="6" zPosition="5" />
        <widget name="scan_fill" position="120,242" size="2,12" backgroundColor="{theme_hex}" transparent="0" cornerRadius="6" zPosition="6" />
        <widget name="scan_pulse" position="120,242" size="140,12" backgroundColor="#FFFFFF" transparent="0" cornerRadius="6" zPosition="7" />
        <widget name="scan_counter" position="100,276" size="740,36" font="Regular;21" foregroundColor="{theme_hex}" transparent="1" halign="center" valign="center" zPosition="5" />
        <widget name="scan_found" position="100,324" size="740,94" font="Regular;20" foregroundColor="#76FF03" transparent="1" halign="center" valign="top" zPosition="5" />

        <eLabel position="40,538" size="260,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="40,582" size="260,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="40,538" size="260,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="340,538" size="260,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="340,582" size="260,6" backgroundColor="#FDD835" cornerRadius="3" zPosition="2" />
        <widget name="key_yellow" position="340,538" size="260,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="640,538" size="260,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="640,582" size="260,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="640,538" size="260,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, media_id, media_type="movie", season=None, episode=None, server_id="hotstar", existing_hosts=None, current_host_id=""):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.media_id = media_id
        self.media_type = media_type
        self.season = season
        self.episode = episode
        self.server_id = str(server_id or "hotstar").strip().lower()
        self.current_host_id = str(current_host_id or "").strip().lower()
        self.hosts = list(existing_hosts) if existing_hosts else []
        self._closed = False
        self._scanning = False
        self._anim_tick = 0
        self._pulse_x = 0
        self._pulse_dir = 1

        srv_lbl = get_stream_server_label(self.server_id)
        self["header"] = Label(f"Hosting Sites — {srv_lbl}")
        self["status"] = Label("Select a hosting site (multi-language hosts show multiple streams)")
        self["key_green"] = Label("OK / Green: Play Host")
        self["key_yellow"] = Label("Yellow: Rescan Hosts")
        self["key_red"] = Label("Cancel")

        self["scan_panel"] = Label("")
        self["scan_title"] = Label("Scanning High-Speed Hosting Sites...")
        self["scan_track"] = Label("")
        self["scan_fill"] = Label("")
        self["scan_pulse"] = Label("")
        self["scan_counter"] = Label("Connecting to server directory...")
        self["scan_found"] = Label("")

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(23)))
        self["list"].l.setItemHeight(scale_coord(54))

        self._anim_timer = eTimer()
        self._anim_timer.callback.append(self._on_anim_tick)

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.apply_selection,
            "green": self.apply_selection,
            "yellow": self.start_scan,
            "cancel": self.close_dialog,
            "red": self.close_dialog,
        }, -1)

        self.onClose.append(self._on_close)
        if self.hosts:
            self.onLayoutFinish.append(lambda: self._set_scan_ui(False))
            self._populate(self.hosts)
        else:
            self.onLayoutFinish.append(self.start_scan)

    def _on_close(self):
        self._closed = True
        try:
            self._anim_timer.stop()
        except Exception:
            pass

    def _set_scan_ui(self, scanning):
        scan_widgets = ("scan_panel", "scan_title", "scan_track", "scan_fill", "scan_pulse", "scan_counter", "scan_found")
        if scanning:
            self["list"].hide()
            for w in scan_widgets:
                self[w].show()
        else:
            for w in scan_widgets:
                self[w].hide()
            self["list"].show()

    def _on_anim_tick(self):
        if self._closed or not self._scanning:
            return
        self._anim_tick += 1
        dots = "." * ((self._anim_tick // 3) % 4)
        self["scan_title"].setText(f"Scanning High-Speed Hosting Sites{dots}")
        max_x = 560  # 700 track - 140 pulse
        self._pulse_x += self._pulse_dir * 32
        if self._pulse_x >= max_x:
            self._pulse_x = max_x
            self._pulse_dir = -1
        elif self._pulse_x <= 0:
            self._pulse_x = 0
            self._pulse_dir = 1
        inst = getattr(self["scan_pulse"], "instance", None)
        if inst is not None:
            try:
                inst.move(scale_point(120 + self._pulse_x, 242))
            except Exception:
                pass

    def _on_scan_progress(self, done, total, ready_names, cur_name):
        if self._closed or not self._scanning:
            return
        if total and total > 0:
            rem = max(0, total - done)
            self["scan_counter"].setText(
                f"Analyzed: {done} / {total}   |   Ready: {len(ready_names)}   |   Remaining: {rem}"
            )
            fill_w = max(8, int(round(700.0 * min(1.0, done / float(total)))))
            f_inst = getattr(self["scan_fill"], "instance", None)
            if f_inst is not None:
                try:
                    f_inst.resize(scale_size(fill_w, 12))
                except Exception:
                    pass
        else:
            self["scan_counter"].setText(f"{cur_name or 'Connecting to server directory'}...")

        if ready_names:
            shown = "  •  ".join(f"{n} ✓" for n in ready_names[:6])
            self["scan_found"].setText(f"Ready: {shown}")
        elif cur_name:
            self["scan_found"].setText(f"Probing: {cur_name}...")

    def _populate(self, hosts):
        self.hosts = list(hosts or [])
        items = []
        active_idx = 0
        if self.hosts:
            auto_entry = {
                "_auto": True,
                "id": "__auto__",
                "name": "★ Auto (Fastest Working Hosting Site)",
                "country": get_stream_server_flag(self.server_id),
            }
            items.append(build_host_entry(auto_entry, is_active=(not self.current_host_id), item_width=860, item_height=54))
            for idx, h in enumerate(self.hosts, 1):
                is_act = (str(h.get("id") or "").lower() == self.current_host_id)
                if is_act:
                    active_idx = idx
                items.append(build_host_entry(h, is_active=is_act, item_width=860, item_height=54))
        self["list"].setList(items)
        if active_idx > 0:
            try:
                self["list"].moveToIndex(active_idx)
            except Exception:
                pass
        if self.hosts:
            self["status"].setText(f"{len(self.hosts)} hosting sites ready — choose one and press OK")
        else:
            self["status"].setText("No ready hosting sites found. Press Yellow to retry.")

    def start_scan(self):
        if self._scanning or self._closed:
            return
        self._scanning = True
        self._anim_tick = 0
        self._pulse_x = 0
        self._pulse_dir = 1
        self["status"].setText("Scanning high-speed hosting sites, please wait...")
        self["scan_title"].setText("Scanning High-Speed Hosting Sites...")
        self["scan_counter"].setText("Connecting to server directory...")
        self["scan_found"].setText("Checking available mirrors...")
        f_inst = getattr(self["scan_fill"], "instance", None)
        if f_inst is not None:
            try:
                f_inst.resize(scale_size(4, 12))
            except Exception:
                pass
        self._set_scan_ui(True)
        self._anim_timer.start(100, False)

        meta = get_stream_server_meta(self.server_id)
        pref_host = meta.get("preferred_host", "")
        pref_lang = meta.get("lang", "")

        def _progress_cb(done, total, ready_names, cur_name):
            if self._closed:
                return
            try:
                from twisted.internet import reactor
                reactor.callFromThread(self._on_scan_progress, done, total, ready_names, cur_name)
            except Exception:
                self._on_scan_progress(done, total, ready_names, cur_name)

        def _worker():
            hosts = []
            err = None
            try:
                from .vsembed_resolver import scan_nxsha_hosts
                hosts = scan_nxsha_hosts(
                    self.media_id,
                    media_type=self.media_type,
                    season=self.season,
                    episode=self.episode,
                    preferred_host=pref_host,
                    preferred_lang=pref_lang,
                    on_progress=_progress_cb,
                )
            except Exception as e:
                err = str(e)

            def _done():
                self._scanning = False
                try:
                    self._anim_timer.stop()
                except Exception:
                    pass
                if self._closed:
                    return
                self._set_scan_ui(False)
                if err:
                    self["status"].setText(f"Scan error: {err}")
                else:
                    self._populate(hosts)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def apply_selection(self):
        sel = self["list"].getCurrent()
        if sel and len(sel) > 0 and isinstance(sel[0], dict):
            if sel[0].get("_auto"):
                self.close(("auto_host", self.server_id))
            else:
                self.close(("host", sel[0]))

    def close_dialog(self):
        self.close(None)


def build_episode_entry(ep, current_episode=1, item_width=560, item_height=54):
    res = [ep]
    ep_num = int(ep.get("episode_number") or 0)
    title = ep.get("title") or f"Episode {ep_num}"
    if ep_num == int(current_episode or 1):
        prefix = "●  "
        suffix = "  [Now]"
        fg = 0x76FF03
    elif ep_num == int(current_episode or 1) + 1:
        prefix = "▶  "
        suffix = "  [Next]"
        fg = 0x00E5FF
    else:
        prefix = "    "
        suffix = ""
        fg = 0xFFFFFF
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(14), 0, scale_coord(item_width - 28), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        f"{prefix}E{ep_num:02d}: {title}{suffix}",
        fg,
        0x00E5FF,
    ))
    return res


class LukaConnectEpisodeDialog(Screen):
    """TV Episode browser with HD episode backdrop preview and plot inside the player."""
    skin = """
    <screen name="LukaConnectEpisodeDialog" position="center,center" size="1480,760" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="1480,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="1480,60" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,16" size="1420,40" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />

        <!-- Left Column: Episode List -->
        <widget name="list" position="30,82" size="580,540" selectionPixmap="{sel_580_54}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Right Column: HD Episode Backdrop + Info -->
        <eLabel position="640,82" size="810,456" backgroundColor="#10131A" cornerRadius="14" zPosition="1" />
        <widget name="ep_backdrop" position="642,84" size="806,452" alphatest="off" scale="1" cornerRadius="12" zPosition="2" />
        <widget name="ep_title" position="640,550" size="810,36" font="Regular;26" foregroundColor="#FFFFFF" transparent="1" halign="left" valign="center" noWrap="1" zPosition="2" />
        <widget name="ep_meta" position="640,586" size="810,28" font="Regular;20" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" noWrap="1" zPosition="2" />
        <widget name="ep_overview" position="640,618" size="810,64" font="Regular;19" foregroundColor="#CCCCCC" transparent="1" halign="left" valign="top" zPosition="2" />

        <!-- Bottom Action Pills -->
        <eLabel position="380,692" size="300,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="380,736" size="300,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="380,692" size="300,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="800,692" size="300,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="800,736" size="300,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="800,692" size="300,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, media_id, current_season=1, current_episode=1, show_title="", episodes=None):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.media_id = media_id
        self.current_season = int(current_season or 1)
        self.current_episode = int(current_episode or 1)
        self.episodes = list(episodes) if episodes else []
        self._closed = False
        self._last_still_url = None

        s_tag = f"Season {self.current_season}"
        head_txt = f"{show_title} — {s_tag} Episodes" if show_title else f"{s_tag} Episodes"
        self["header"] = Label(head_txt)
        self["ep_backdrop"] = Pixmap()
        self["ep_title"] = Label("Loading episodes...")
        self["ep_meta"] = Label("")
        self["ep_overview"] = Label("")
        self["key_green"] = Label("OK / Green: Play Episode")
        self["key_red"] = Label("Cancel")

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(22)))
        self["list"].l.setItemHeight(scale_coord(54))
        self["list"].onSelectionChanged.append(self._on_selection_changed)

        self.picload_still = ePicLoad()
        self.picload_still.PictureData.get().append(self._paint_still_cb)

        self._preview_timer = eTimer()
        self._preview_timer.callback.append(self._load_current_preview)

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.apply_selection,
            "green": self.apply_selection,
            "cancel": self.close_dialog,
            "red": self.close_dialog,
        }, -1)

        self.onClose.append(self._on_close)
        if self.episodes:
            self.onLayoutFinish.append(lambda: self._populate(self.episodes))
        else:
            self.onLayoutFinish.append(self._fetch_episodes)

    def _on_close(self):
        self._closed = True
        self._preview_timer.stop()
        try:
            del self.picload_still
        except Exception:
            pass

    def _fetch_episodes(self):
        def _worker():
            eps = []
            try:
                from .tmdb_imdb import get_season_episodes_list
                eps = get_season_episodes_list(self.media_id, self.current_season)
            except Exception:
                eps = []

            def _done():
                if not self._closed:
                    self._populate(eps)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def _populate(self, eps):
        self.episodes = list(eps or [])
        items = [build_episode_entry(ep, current_episode=self.current_episode, item_width=560, item_height=54) for ep in self.episodes]
        self["list"].setList(items)
        # Focus the next episode if available, otherwise current episode
        target_ep = self.current_episode + 1
        focus_idx = 0
        for idx, ep in enumerate(self.episodes):
            if int(ep.get("episode_number") or 0) == target_ep:
                focus_idx = idx
                break
            if int(ep.get("episode_number") or 0) == self.current_episode:
                focus_idx = idx
        if focus_idx > 0:
            try:
                self["list"].moveToIndex(focus_idx)
            except Exception:
                pass
        self._load_current_preview()

    def _on_selection_changed(self):
        self._preview_timer.stop()
        self._preview_timer.start(180, True)

    def _load_current_preview(self):
        if self._closed:
            return
        sel = self["list"].getCurrent()
        if not sel or not isinstance(sel[0], dict):
            return
        ep = sel[0]
        ep_num = int(ep.get("episode_number") or 0)
        self["ep_title"].setText(f"S{self.current_season:02d}E{ep_num:02d} — {ep.get('title') or f'Episode {ep_num}'}")
        meta_parts = []
        if ep.get("air_date"):
            meta_parts.append(f"Air Date: {ep['air_date']}")
        if ep.get("runtime"):
            meta_parts.append(f"{ep['runtime']} min")
        self["ep_meta"].setText("   |   ".join(meta_parts))
        self["ep_overview"].setText(ep.get("overview") or "No episode synopsis available.")

        still_url = ep.get("still_url") or ""
        if still_url and still_url != self._last_still_url:
            self._last_still_url = still_url
            download_image_async(still_url, self._on_still_downloaded)
        elif not still_url:
            self._last_still_url = None
            self["ep_backdrop"].hide()

    def _on_still_downloaded(self, path):
        if self._closed or not path or not os.path.exists(path):
            return
        try:
            sz = self["ep_backdrop"].instance.size()
            bw = sz.width() if sz else scale_coord(806)
            bh = sz.height() if sz else scale_coord(452)
            self.picload_still.setPara((bw, bh, 1, 1, False, 1, "#10131A"))
            self.picload_still.startDecode(path)
        except Exception:
            pass

    def _paint_still_cb(self, picInfo=None):
        if self._closed:
            return
        try:
            ptr = self.picload_still.getData()
            if ptr is not None:
                self["ep_backdrop"].instance.setPixmap(ptr)
                if hasattr(self["ep_backdrop"].instance, "setScale"):
                    self["ep_backdrop"].instance.setScale(1)
                self["ep_backdrop"].show()
        except Exception:
            pass

    def apply_selection(self):
        sel = self["list"].getCurrent()
        if sel and len(sel) > 0 and isinstance(sel[0], dict):
            ep = sel[0]
            self.close((int(ep.get("season_number") or self.current_season), int(ep.get("episode_number") or 1), ep))
        else:
            self.close(None)

    def close_dialog(self):
        self.close(None)


class LukaConnectSubtitleDialog(Screen):
    """Modern modal dialog for subtitle track selection with flags, icons, and Yellow language switcher."""
    skin = """
    <screen name="LukaConnectSubtitleDialog" position="center,center" size="1000,640" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="1000,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="1000,60" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,15" size="940,40" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />
        <widget name="list" position="30,80" size="940,468" selectionPixmap="{sel_940_52}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="45,568" size="280,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="45,612" size="280,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="45,568" size="280,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="360,568" size="280,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="360,612" size="280,6" backgroundColor="#FDD835" cornerRadius="3" zPosition="2" />
        <widget name="key_yellow" position="360,568" size="280,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="675,568" size="280,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="675,612" size="280,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="675,568" size="280,44" font="Regular;21" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, subtitles, active_sub_url, imdb_id="", season=None, episode=None):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.lang_keys = [k for k, _ in SUB_LANG_CHOICES]
        self.lang_labels = dict(SUB_LANG_CHOICES)
        self.target_lang = get_sub_lang()
        if self.target_lang not in self.lang_keys:
            self.target_lang = self.lang_keys[0]
        self.active_sub_url = active_sub_url
        self.all_subtitles = subtitles if isinstance(subtitles, list) else []
        self.imdb_id = imdb_id or ""
        self.season = season
        self.episode = episode
        self._fetched_langs = {self.target_lang}
        self._fetching_lang = None
        self._is_closed = False

        self["header"] = Label("Select Subtitle Track")
        self["key_green"] = Label("OK / Green: Load")
        self["key_yellow"] = Label("")
        self["key_red"] = Label("Red: Turn Off")

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(24)))
        self["list"].l.setItemHeight(scale_coord(52))

        self._rebuild_list()

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.apply_selection,
            "green": self.apply_selection,
            "yellow": self.cycle_language,
            "cancel": self.close_dialog,
            "red": self.disable_subtitles
        }, -1)
        self.onClose.append(self._on_close)

    def _on_close(self):
        self._is_closed = True

    def _rebuild_list(self, status_suffix=""):
        self.subtitles = [
            s for s in self.all_subtitles
            if normalize_sub_lang(s.get("language") or s.get("lang") or "") == self.target_lang
        ]
        lang_label = self.lang_labels.get(self.target_lang, self.target_lang.upper())
        log_info(
            "[SUBS] Subtitle dialog list: target_lang=%s (%s), total_found=%d, matching=%d",
            self.target_lang, lang_label, len(self.all_subtitles), len(self.subtitles)
        )

        header_text = f"Select Subtitle Track — {lang_label} ({len(self.subtitles)})"
        if status_suffix:
            header_text += f"  {status_suffix}"
        self["header"].setText(header_text)
        self["key_yellow"].setText(f"Lang: {lang_label}")

        items = [
            build_subtitle_entry(
                "Disable Subtitles (Turn Off)",
                "OFF",
                icon_file="sub_off.png",
                is_active=(self.active_sub_url is None),
                item_width=910,
                item_height=52,
            ),
            build_subtitle_entry(
                "Search & Download External Subtitle (SubsSupportPro)",
                "SUBSSUPPORTPRO",
                icon_file="subssupportpro.png",
                is_active=False,
                item_width=910,
                item_height=52,
            ),
            build_subtitle_entry(
                "Customize Subtitle Style (Live Preview)",
                "SUB_STYLE",
                is_active=False,
                item_width=910,
                item_height=52,
            ),
        ]
        active_idx = 0
        for idx, s in enumerate(self.subtitles, start=3):
            is_active = (s.get("url") == self.active_sub_url)
            if is_active:
                active_idx = idx
            lang = normalize_sub_lang(s.get("language") or self.target_lang)
            name = s.get("name") or "Subtitle"
            items.append(build_subtitle_entry(name, s, lang_code=lang, is_active=is_active, item_width=910, item_height=52))

        self["list"].setList(items)
        if active_idx > 0:
            try:
                self["list"].moveToIndex(active_idx)
            except Exception:
                pass

    def cycle_language(self):
        """Cycles displayed subtitle language (Yellow button) and fetches tracks on demand."""
        idx = (self.lang_keys.index(self.target_lang) + 1) % len(self.lang_keys)
        self.target_lang = self.lang_keys[idx]
        lang_code = self.target_lang
        lang_label = self.lang_labels.get(lang_code, lang_code.upper())
        log_info("[SUBS] Switched subtitle dialog language to %s (%s)", lang_code, lang_label)

        has_any = any(
            normalize_sub_lang(s.get("language") or s.get("lang") or "") == lang_code
            for s in self.all_subtitles
        )
        if has_any or lang_code in self._fetched_langs or not self.imdb_id:
            self._rebuild_list()
            return

        # Fetch subtitles for newly selected language in background
        self._fetching_lang = lang_code
        self._rebuild_list(status_suffix="— Loading...")

        def _worker():
            fetched = []
            try:
                from .vsembed_resolver import fetch_opensubtitles
                fetched = fetch_opensubtitles(
                    self.imdb_id, season=self.season, episode=self.episode, lang=lang_code
                ) or []
            except Exception as e:
                log_warn("[SUBS] Background fetch error for %s: %s", lang_code, e)

            def _apply():
                if self._is_closed:
                    return
                self._fetched_langs.add(lang_code)
                existing_urls = {s.get("url") for s in self.all_subtitles if isinstance(s, dict)}
                for sub in fetched:
                    if isinstance(sub, dict) and sub.get("url") not in existing_urls:
                        self.all_subtitles.append(sub)
                        existing_urls.add(sub.get("url"))
                if self.target_lang == lang_code:
                    self._rebuild_list()

            try:
                from twisted.internet import reactor  # type: ignore
                reactor.callFromThread(_apply)
            except Exception:
                _apply()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

    def apply_selection(self):
        sel = self["list"].getCurrent()
        if sel:
            self.close(sel[0])
        else:
            self.close(None)

    def disable_subtitles(self):
        self.close("OFF")

    def close_dialog(self):
        self.close(None)



class LukaConnectInstantSubStyleDialog(Screen):
    """
    Instant Subtitle Customization dialog opened during playback (MENU key or Subtitle menu).
    Applies Color, Size, Position, Font, Background, and Transparency LIVE in real time!
    """
    skin = """
    <screen name="LukaConnectInstantSubStyleDialog" position="center,60" size="880,530" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="880,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="880,58" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,14" size="820,40" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />

        <widget name="list" position="30,78" size="820,324" selectionPixmap="{sel_820_54}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <widget name="hint" position="30,414" size="820,28" font="Regular;20" foregroundColor="#9AA4B2" transparent="1" halign="center" valign="center" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="160,456" size="250,48" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="160,498" size="250,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="160,456" size="250,42" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="470,456" size="250,48" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="470,498" size="250,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="470,456" size="250,42" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, sub_overlay=None):
        Screen.__init__(self, session)
        self.session = session
        self.sub_overlay = sub_overlay
        self.skin = get_adapted_skin(self.skin)

        self["header"] = Label("Instant Subtitle Style (Live Preview)")
        self["hint"] = Label("LEFT / RIGHT: Adjust Live   |   OK / GREEN: Save   |   RED / EXIT: Revert")
        self["key_green"] = Label("Save & Close")
        self["key_red"] = Label("Cancel / Revert")

        self.color_keys = [k for k, _ in SUB_COLOR_CHOICES]
        self.color_labels = dict(SUB_COLOR_CHOICES)
        self.size_keys = [k for k, _ in SUB_SIZE_CHOICES]
        self.size_labels = dict(SUB_SIZE_CHOICES)
        self.pos_keys = [k for k, _ in SUB_POS_CHOICES]
        self.pos_labels = dict(SUB_POS_CHOICES)
        sys_fonts = get_available_system_fonts()
        self.font_keys = [k for k, _ in sys_fonts]
        self.font_labels = dict(sys_fonts)
        self.bg_trans_keys = [k for k, _ in SUB_BG_TRANS_CHOICES]
        self.bg_trans_labels = dict(SUB_BG_TRANS_CHOICES)
        self.outline_keys = [k for k, _ in SUB_OUTLINE_CHOICES]
        self.outline_labels = dict(SUB_OUTLINE_CHOICES)
        self.outline_color_keys = [k for k, _ in SUB_OUTLINE_COLOR_CHOICES]
        self.outline_color_labels = dict(SUB_OUTLINE_COLOR_CHOICES)

        self.orig_values = {
            "sub_color": get_sub_color(),
            "sub_size": str(get_sub_size()),
            "sub_pos": str(get_sub_pos()),
            "sub_font": get_sub_font(),
            "sub_outline": str(get_sub_outline()),
            "sub_outline_color": get_sub_outline_color(),
            "sub_bg": get_sub_bg(),
            "sub_bg_trans": str(get_sub_bg_trans()),
        }
        self.cur = dict(self.orig_values)
        if self.cur["sub_color"] not in self.color_keys:
            self.cur["sub_color"] = self.color_keys[0]
        if self.cur["sub_size"] not in self.size_keys:
            self.cur["sub_size"] = "42"
        if self.cur["sub_pos"] not in self.pos_keys:
            self.cur["sub_pos"] = "60"
        if self.cur["sub_font"] not in self.font_keys:
            self.cur["sub_font"] = "Regular"
        if self.cur["sub_outline"] not in self.outline_keys:
            self.cur["sub_outline"] = "0"
        if self.cur["sub_outline_color"] not in self.outline_color_keys:
            self.cur["sub_outline_color"] = "#000000"
        if self.cur["sub_bg_trans"] not in self.bg_trans_keys:
            self.cur["sub_bg_trans"] = "40"

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(23)))
        self["list"].l.setItemHeight(scale_coord(54))

        self._rebuild_list()

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions", "DirectionActions"], {
            "ok": self.save_and_close,
            "green": self.save_and_close,
            "cancel": self.cancel_and_revert,
            "red": self.cancel_and_revert,
            "left": lambda: self._toggle(-1),
            "right": lambda: self._toggle(1),
        }, -1)

        self.onLayoutFinish.append(self._enable_live_preview)

    def _hex_to_int(self, h):
        try:
            return int(str(h).lstrip("#"), 16)
        except Exception:
            return 0x00E5FF

    def _build_row(self, label, val_text, tag, val_color):
        w, h = 795, 54
        left_w = int(w * 0.50)
        rx = left_w + 10
        rw = w - rx - 15
        return [
            tag,
            (eListboxPythonMultiContent.TYPE_TEXT, scale_coord(20), 0, scale_coord(left_w), scale_coord(h), 0, RT_HALIGN_LEFT | RT_VALIGN_CENTER, label, 0xFFFFFF, 0xFFFFFF),
            (eListboxPythonMultiContent.TYPE_TEXT, scale_coord(rx), 0, scale_coord(rw), scale_coord(h), 0, RT_HALIGN_RIGHT | RT_VALIGN_CENTER, f"<  {val_text}  >", val_color, val_color),
        ]

    def _readable_color_int(self, hex_str, fallback_int):
        val = self._hex_to_int(hex_str)
        r = (val >> 16) & 0xFF
        g = (val >> 8) & 0xFF
        b = val & 0xFF
        if (0.299 * r + 0.587 * g + 0.114 * b) < 85:
            return fallback_int
        return val

    def _rebuild_list(self, keep_idx=None):
        accent = self._hex_to_int(get_theme_hex())
        sub_c = self._hex_to_int(self.cur["sub_color"])
        out_c = self._readable_color_int(self.cur["sub_outline_color"], accent)
        items = [
            self._build_row("Subtitle Color", self.color_labels.get(self.cur["sub_color"], "Yellow"), "sub_color", sub_c),
            self._build_row("Subtitle Font Size", self.size_labels.get(self.cur["sub_size"], self.cur["sub_size"]), "sub_size", accent),
            self._build_row("Subtitle Position", self.pos_labels.get(self.cur["sub_pos"], self.cur["sub_pos"]), "sub_pos", accent),
            self._build_row("Subtitle Font Type", self.font_labels.get(self.cur["sub_font"], "Default (Regular)"), "sub_font", accent),
            self._build_row("Subtitle Outline", self.outline_labels.get(self.cur["sub_outline"], "Off"), "sub_outline", 0x76FF03 if self.cur["sub_outline"] != "0" else 0xFF5252),
        ]
        if self.cur["sub_outline"] != "0":
            items.append(
                self._build_row("Outline Color", self.outline_color_labels.get(self.cur["sub_outline_color"], "Pitch Black"), "sub_outline_color", out_c)
            )
        items.append(
            self._build_row("Subtitle Background", "YES" if self.cur["sub_bg"] else "NO", "sub_bg", 0x76FF03 if self.cur["sub_bg"] else 0xFF5252)
        )
        if self.cur["sub_bg"]:
            items.append(
                self._build_row("BG Transparency", self.bg_trans_labels.get(self.cur["sub_bg_trans"], f"{self.cur['sub_bg_trans']}%"), "sub_bg_trans", accent)
            )
        self["list"].setList(items)
        if keep_idx is not None:
            try:
                self["list"].moveToIndex(min(keep_idx, len(items) - 1))
            except Exception:
                pass

    def _apply_live_values(self, vals):
        try:
            from Components.config import config
            cfg = config.plugins.LukaConnect
            cfg.sub_color.value = vals["sub_color"]
            cfg.sub_size.value = vals["sub_size"]
            cfg.sub_pos.value = vals["sub_pos"]
            cfg.sub_font.value = vals["sub_font"]
            cfg.sub_outline.value = vals["sub_outline"]
            cfg.sub_outline_color.value = vals["sub_outline_color"]
            cfg.sub_bg.value = vals["sub_bg"]
            cfg.sub_bg_trans.value = vals["sub_bg_trans"]
        except Exception:
            pass
        if self.sub_overlay:
            self.sub_overlay.apply_subtitle_style()
            self.sub_overlay.show()

    def _enable_live_preview(self):
        if self.sub_overlay:
            self.sub_overlay.set_preview_mode(True)
            self._apply_live_values(self.cur)

    def _disable_live_preview(self):
        if self.sub_overlay:
            self.sub_overlay.set_preview_mode(False)

    def _toggle(self, delta):
        sel = self["list"].getCurrent()
        if not sel:
            return
        idx_row = self["list"].getSelectedIndex()
        tag = sel[0]
        if tag == "sub_color":
            self.cur["sub_color"] = self.color_keys[(self.color_keys.index(self.cur["sub_color"]) + delta) % len(self.color_keys)]
        elif tag == "sub_size":
            self.cur["sub_size"] = self.size_keys[(self.size_keys.index(self.cur["sub_size"]) + delta) % len(self.size_keys)]
        elif tag == "sub_pos":
            self.cur["sub_pos"] = self.pos_keys[(self.pos_keys.index(self.cur["sub_pos"]) + delta) % len(self.pos_keys)]
        elif tag == "sub_font":
            self.cur["sub_font"] = self.font_keys[(self.font_keys.index(self.cur["sub_font"]) + delta) % len(self.font_keys)]
        elif tag == "sub_outline":
            self.cur["sub_outline"] = self.outline_keys[(self.outline_keys.index(self.cur["sub_outline"]) + delta) % len(self.outline_keys)]
        elif tag == "sub_outline_color":
            self.cur["sub_outline_color"] = self.outline_color_keys[(self.outline_color_keys.index(self.cur["sub_outline_color"]) + delta) % len(self.outline_color_keys)]
        elif tag == "sub_bg":
            self.cur["sub_bg"] = not self.cur["sub_bg"]
        elif tag == "sub_bg_trans":
            self.cur["sub_bg_trans"] = self.bg_trans_keys[(self.bg_trans_keys.index(self.cur["sub_bg_trans"]) + delta) % len(self.bg_trans_keys)]
        self._apply_live_values(self.cur)
        self._rebuild_list(keep_idx=idx_row)

    def save_and_close(self):
        self._apply_live_values(self.cur)
        try:
            from Components.config import config
            config.plugins.LukaConnect.save()
        except Exception:
            pass
        self._disable_live_preview()
        self.close(True)

    def cancel_and_revert(self):
        self._apply_live_values(self.orig_values)
        self._disable_live_preview()
        self.close(False)


class LukaConnectLogoOverlay(Screen):
    """Floating movie/series clearlogo overlay displayed with the infobar at Top Right or Top Left."""
    SKIN_TOP_RIGHT = """
    <screen name="LukaConnectLogoOverlay" position="1440,35" size="430,170" zPosition="150" backgroundColor="#ff000000" flags="wfNoBorder">
        <widget name="logo" position="10,10" size="410,150" alphatest="blend" scale="1" transparent="1" zPosition="151" />
    </screen>
    """
    SKIN_TOP_LEFT = """
    <screen name="LukaConnectLogoOverlay" position="50,35" size="430,170" zPosition="150" backgroundColor="#ff000000" flags="wfNoBorder">
        <widget name="logo" position="10,10" size="410,150" alphatest="blend" scale="1" transparent="1" zPosition="151" />
    </screen>
    """

    def __init__(self, session, position="top_right"):
        Screen.__init__(self, session)
        raw_skin = self.SKIN_TOP_LEFT if position == "top_left" else self.SKIN_TOP_RIGHT
        self.skin = get_adapted_skin(raw_skin)
        self["logo"] = Pixmap()
        self.has_logo = False
        self.picload = ePicLoad()
        self.picload.PictureData.get().append(self._on_logo_decoded)

    def load_logo_file(self, local_path):
        if not local_path or not os.path.exists(local_path):
            return
        # Load transparent PNG directly via loadPNG first so full 32-bit alpha transparency is preserved
        ptr = None
        try:
            ptr = loadPNG(local_path)
        except Exception:
            ptr = None

        if ptr and getattr(self["logo"], "instance", None):
            try:
                self["logo"].instance.setPixmap(ptr)
                self.has_logo = True
                return
            except Exception:
                pass

        # Fallback to ePicLoad with fully transparent ARGB background (#ff000000)
        try:
            self.picload.setPara((scale_coord(410), scale_coord(150), 1, 1, 0, 1, "#ff000000"))
            self.picload.startDecode(local_path)
        except Exception:
            pass

    def _on_logo_decoded(self, picInfo=None):
        try:
            ptr = self.picload.getData()
            if ptr and getattr(self["logo"], "instance", None):
                self["logo"].instance.setPixmap(ptr)
                self.has_logo = True
        except Exception:
            pass


class LukaConnectSubtitleOverlay(Screen):
    """High-contrast on-screen text subtitle overlay positioned cleanly at the bottom."""
    skin = """
    <screen name="LukaConnectSubtitleOverlay" position="160,860" size="1600,180" zPosition="120" backgroundColor="#ff000000" flags="wfNoBorder">
        <widget name="subtitles" position="0,0" size="1600,180" font="Regular;42" halign="center" valign="bottom" transparent="1" foregroundColor="#FFFF00" backgroundColor="#000000" zPosition="121" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.skin = get_adapted_skin(self.skin)
        self["subtitles"] = Label("")
        self.sub_entries = []
        self.timer = eTimer()
        self.timer.callback.append(self.update_subtitles)
        self.current_pts = 0
        self.suppressed = False
        self.preview_mode = False
        self.last_text = None
        self.onLayoutFinish.append(self.apply_subtitle_style)

    def set_preview_mode(self, enabled):
        self.preview_mode = bool(enabled)
        if self.preview_mode:
            self.suppressed = False
            self.apply_subtitle_style()
            if not self["subtitles"].getText():
                self["subtitles"].setText("Sample Subtitle Preview\nتجربة تنسيق الترجمة")
            self.show()
        else:
            self.last_text = None
            if self.sub_entries:
                self.update_subtitles()
            else:
                self["subtitles"].setText("")
                self.hide()

    def apply_subtitle_style(self):
        """Applies user-configured subtitle font, size, color, position, and background transparency."""
        try:
            sub_size = get_sub_size()
            sub_color = get_sub_color()
            sub_pos = get_sub_pos()
            sub_font = get_sub_font()
            sub_outline = get_sub_outline()
            sub_outline_color = get_sub_outline_color()
            sub_bg = get_sub_bg()
            sub_bg_trans = get_sub_bg_trans()

            font_name = "Regular"
            if sub_font and sub_font != "Regular" and os.path.exists(sub_font):
                base_alias = re.sub(r"[^A-Za-z0-9_]", "_", os.path.splitext(os.path.basename(sub_font))[0])
                alias = f"LCSub_{base_alias}"
                if addFont is not None:
                    try:
                        # Pass is_replacement=1 so Enigma2's fontRenderClass overrides
                        # ArabicSavior's global replacement font while our player is active!
                        addFont(sub_font, alias, 100, 1)
                        _REGISTERED_SUB_FONTS[sub_font] = alias
                    except Exception:
                        alias = _REGISTERED_SUB_FONTS.get(sub_font)
                if alias:
                    font_name = alias
            else:
                # Restoring "Regular" (Default): re-apply ArabicSavior font if active
                self._restore_arabic_savior_font()

            lbl = self["subtitles"]
            if getattr(lbl, "instance", None):
                lbl.instance.setFont(gFont(font_name, scale_coord(sub_size)))
                if parseColor is not None:
                    lbl.instance.setForegroundColor(parseColor(sub_color))
                    if sub_bg:
                        # 0% = opaque (#00000000), 90% = 90% transparent (#E6000000)
                        alpha = int(round(max(0, min(90, sub_bg_trans)) * 255 / 100.0))
                        lbl.instance.setTransparent(0)
                        lbl.instance.setBackgroundColor(parseColor(f"#{alpha:02X}000000"))
                    else:
                        lbl.instance.setTransparent(1)
                        lbl.instance.setBackgroundColor(parseColor("#ff000000"))
                    if hasattr(lbl.instance, "setBorderWidth"):
                        lbl.instance.setBorderWidth(scale_coord(sub_outline) if sub_outline > 0 else 0)
                    if sub_outline > 0 and hasattr(lbl.instance, "setBorderColor"):
                        lbl.instance.setBorderColor(parseColor(sub_outline_color))
                # Force eLabel to flush cached glyph layout & repaint immediately with the new font
                cur_txt = lbl.getText()
                if cur_txt:
                    lbl.setText("")
                    lbl.setText(cur_txt)

            # Reposition overlay according to configured bottom offset (sub_pos)
            if getattr(self, "instance", None):
                y_pos = max(100, 1080 - 180 - sub_pos)
                self.instance.move(scale_point(160, y_pos))
        except Exception as e:
            print("[LukaConnect] Subtitle style error:", e)

    def _restore_arabic_savior_font(self):
        """Restores ArabicSavior's global replacement font if ArabicSavior is installed & active."""
        if addFont is None:
            return
        try:
            from Components.config import config
            if hasattr(config, "ArabicSavior") and getattr(config.ArabicSavior, "active", None) and config.ArabicSavior.active.value:
                as_font = config.ArabicSavior.fonts.value
                as_scale = int(config.ArabicSavior.font_scale.value)
                if as_font and os.path.exists(as_font):
                    addFont(as_font, "ArabicFont", as_scale, 1)
        except Exception:
            pass

    def set_suppressed(self, suppressed):
        self.suppressed = bool(suppressed)
        if self.suppressed:
            self.last_text = ""
            self["subtitles"].setText("")
            self.hide()
        else:
            if self.sub_entries:
                self.last_text = None
                self.update_subtitles()

    def set_srt_file(self, file_path, lang_code=None):
        self.sub_entries = []
        self.last_text = None
        if not file_path or not os.path.exists(file_path):
            self["subtitles"].setText("")
            self.timer.stop()
            self.hide()
            return

        try:
            content = None
            norm_lang = normalize_sub_lang(lang_code or get_sub_lang())
            if norm_lang == "ro":
                fallback_encs = ("cp1250", "iso-8859-2", "iso-8859-16", "cp1252", "cp1256")
            elif norm_lang == "bg":
                fallback_encs = ("cp1251", "iso-8859-5", "koi8-r", "cp1250", "cp1252")
            elif norm_lang == "el":
                fallback_encs = ("cp1253", "iso-8859-7", "cp1252")
            elif norm_lang == "tr":
                fallback_encs = ("cp1254", "iso-8859-9", "cp1252")
            elif norm_lang in ("sr", "hr", "sq"):
                fallback_encs = ("cp1250", "cp1251", "iso-8859-2", "cp1252")
            elif norm_lang == "ar":
                fallback_encs = ("cp1256", "iso-8859-6", "cp1252")
            else:
                fallback_encs = ("cp1252", "iso-8859-1", "cp1250", "cp1251", "cp1256")
            for enc in ("utf-8-sig", "utf-8") + fallback_encs:
                try:
                    with open(file_path, "r", encoding=enc) as f:
                        content = f.read()
                    break
                except UnicodeDecodeError:
                    continue
            if content is None:
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()

            content = content.replace("\r\n", "\n").replace("\r", "\n")
            for ch in ("\u200e", "\u200f", "\u202a", "\u202b", "\u202c"):
                content = content.replace(ch, "")

            ext = os.path.splitext(file_path)[1].lower()
            if ext in (".ass", ".ssa") or "[Events]" in content or "Dialogue:" in content:
                self._parse_ass_ssa(content)
            elif re.search(r"^\{\d+\}\{\d+\}", content, re.M):
                self._parse_microdvd_sub(content)
            elif re.search(r"^\d+:\d+:\d+[.,]\d+,\d+:\d+:\d+[.,]\d+", content, re.M):
                self._parse_subviewer_sub(content)
            else:
                self._parse_srt_vtt(content)

            self.sub_entries.sort(key=lambda x: x[0])
            self.apply_subtitle_style()
            self.timer.start(200)
            if not self.suppressed:
                self.update_subtitles()
        except Exception as e:
            print("[LukaConnect] Subtitle parse error:", e)

    def _parse_srt_vtt(self, content):
        blocks = re.split(r'\n\s*\n', content.strip())
        for b in blocks:
            lines = [ln.strip() for ln in b.strip().splitlines() if ln.strip()]
            if len(lines) >= 2:
                time_idx = -1
                for idx, ln in enumerate(lines):
                    if "-->" in ln:
                        time_idx = idx
                        break
                if time_idx != -1 and time_idx + 1 < len(lines):
                    m = re.search(
                        r'((?:\d+:)?\d+:\d+[,.]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[,.]\d+)',
                        lines[time_idx],
                    )
                    if m:
                        start_pts = self._time_to_ms(m.group(1))
                        end_pts = self._time_to_ms(m.group(2))
                        text = "\n".join(lines[time_idx + 1:])
                        text = re.sub(r'<[^>]+>', '', text)
                        self.sub_entries.append((start_pts, end_pts, text))

    def _parse_ass_ssa(self, content):
        """Parses Advanced SubStation Alpha (.ass / .ssa) Dialogue lines."""
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line.startswith("Dialogue:"):
                continue
            body = line[len("Dialogue:"):].strip()
            parts = body.split(",", 9)
            if len(parts) < 10:
                continue
            start_pts = self._time_to_ms(parts[1].strip())
            end_pts = self._time_to_ms(parts[2].strip())
            text = parts[9]
            # Strip ASS override tags {...} and normalize line breaks
            text = re.sub(r'\{[^}]*\}', '', text)
            text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()
            if text:
                self.sub_entries.append((start_pts, end_pts, text))

    def _get_live_fps(self):
        try:
            service = self.session.nav.getCurrentService()
            info = service and service.info()
            if info:
                fr = info.getInfo(iServiceInformation.sFrameRate)
                if fr and fr > 0:
                    return fr / 1000.0 if fr > 1000 else float(fr)
        except Exception:
            pass
        return 23.976

    def _parse_microdvd_sub(self, content):
        """Parses MicroDVD (.sub) frame-based cues: {start}{end}text|line2."""
        fps = self._get_live_fps()
        for raw_line in content.splitlines():
            line = raw_line.strip()
            m = re.match(r'^\{(\d+)\}\{(\d+)\}(.+)$', line)
            if not m:
                continue
            start_f = int(m.group(1))
            end_f = int(m.group(2))
            text = m.group(3)
            # Check for FPS hint on frame {1}{1}23.976
            if start_f <= 1 and end_f <= 1:
                try:
                    val = float(text.strip())
                    if 15.0 <= val <= 60.0:
                        fps = val
                        continue
                except ValueError:
                    pass
            text = re.sub(r'\{[^}]*\}', '', text).replace("|", "\n").strip()
            if text:
                start_ms = int(round((start_f / fps) * 1000.0))
                end_ms = int(round((end_f / fps) * 1000.0))
                self.sub_entries.append((start_ms, end_ms, text))

    def _parse_subviewer_sub(self, content):
        """Parses SubViewer (.sub) timestamped blocks: HH:MM:SS.cc,HH:MM:SS.cc."""
        blocks = re.split(r'\n\s*\n', content.strip())
        for b in blocks:
            lines = [ln.strip() for ln in b.strip().splitlines() if ln.strip()]
            if len(lines) < 2:
                continue
            m = re.match(r'^(\d+:\d+:\d+[.,]\d+),(\d+:\d+:\d+[.,]\d+)$', lines[0])
            if not m:
                continue
            start_ms = self._time_to_ms(m.group(1))
            end_ms = self._time_to_ms(m.group(2))
            text = "\n".join(lines[1:]).replace("[br]", "\n")
            text = re.sub(r'<[^>]+>', '', text).strip()
            if text:
                self.sub_entries.append((start_ms, end_ms, text))

    def _time_to_ms(self, t_str):
        t_str = t_str.replace(",", ".")
        parts = t_str.split(":")
        if len(parts) == 2:
            h, m, s = 0, int(parts[0]), float(parts[1])
        else:
            h, m, s = int(parts[0]), int(parts[1]), float(parts[2])
        return int((h * 3600 + m * 60 + s) * 1000)

    def update_pts(self, ms):
        self.current_pts = ms

    def update_subtitles(self):
        if self.preview_mode or self.suppressed or not self.sub_entries:
            return
        try:
            service = self.session.nav.getCurrentService()
            seek = service.seek() if service else None
            pos = seek.getPlayPosition() if seek else None
            if pos and not pos[0] and pos[1] >= 0:
                self.current_pts = int(pos[1]) // 90
        except Exception:
            pass

        curr = self.current_pts
        active_text = ""
        for start, end, text in self.sub_entries:
            if start <= curr <= end:
                active_text = text
                break
        if active_text != self.last_text:
            self.last_text = active_text
            self["subtitles"].setText(active_text)
            if active_text:
                self.show()
            else:
                self.hide()


class LukaConnectQuickSeekDialog(Screen):
    """Quick Seek popup matching MyStreamer: enter minutes and toggle forward/backward."""
    skin = """
    <screen name="LukaConnectQuickSeekDialog" position="center,center" size="620,260" title="Quick Seek" backgroundColor="#181B22" flags="wfNoBorder">
        <eLabel position="0,0" size="620,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="620,45" backgroundColor="#10131A" zPosition="1" />
        <widget name="dialog_title" position="20,10" size="580,35" font="Regular;26" foregroundColor="#FFFFFF" backgroundColor="#10131A" transparent="1" halign="left" zPosition="2" />

        <widget name="direction_label" position="30,65" size="560,40" font="Regular;32" foregroundColor="{theme_hex}" backgroundColor="#181B22" transparent="1" halign="center" zPosition="2" />

        <eLabel position="160,115" size="300,55" backgroundColor="#10131A" zPosition="1" />
        <widget name="input_display" position="160,120" size="300,45" font="Regular;38" foregroundColor="#FFFFFF" backgroundColor="#10131A" transparent="1" halign="center" zPosition="2" />

        <eLabel position="0,185" size="620,75" backgroundColor="#10131A" zPosition="1" />
        <widget name="hint_keys" position="15,192" size="590,30" font="Regular;20" foregroundColor="#DDDDDD" backgroundColor="#10131A" transparent="1" halign="center" zPosition="2" />
        <widget name="hint_actions" position="15,224" size="590,30" font="Regular;20" foregroundColor="#888888" backgroundColor="#10131A" transparent="1" halign="center" zPosition="2" />
    </screen>
    """

    def __init__(self, session, initial_direction=1):
        self.skin = get_adapted_skin(LukaConnectQuickSeekDialog.skin)
        Screen.__init__(self, session)
        self.session = session
        self.direction = 1 if initial_direction >= 0 else -1
        self.entered_digits = ""

        self["dialog_title"] = Label("Quick Seek")
        self["direction_label"] = Label("")
        self["input_display"] = Label("-- min")
        self["hint_keys"] = Label(
            "0-9: Enter Minutes   |   LEFT / RIGHT: Toggle (+ / -)")
        self["hint_actions"] = Label(
            "OK: Jump to Time   |   BLUE: Backspace   |   EXIT: Cancel")

        self["actions"] = ActionMap(["NumberActions", "SetupActions", "DirectionActions", "ColorActions"], {
            "0": lambda: self.key_digit("0"),
            "1": lambda: self.key_digit("1"),
            "2": lambda: self.key_digit("2"),
            "3": lambda: self.key_digit("3"),
            "4": lambda: self.key_digit("4"),
            "5": lambda: self.key_digit("5"),
            "6": lambda: self.key_digit("6"),
            "7": lambda: self.key_digit("7"),
            "8": lambda: self.key_digit("8"),
            "9": lambda: self.key_digit("9"),
            "left": self.set_direction_backward,
            "right": self.set_direction_forward,
            "up": self.toggle_direction,
            "down": self.toggle_direction,
            "ok": self.key_ok,
            "green": self.key_ok,
            "cancel": self.key_cancel,
            "red": self.key_cancel,
            "blue": self.key_backspace,
            "yellow": self.key_clear,
        }, -1)

        self.onLayoutFinish.append(self.update_display)

    def update_display(self):
        dir_text = ">> Seek Forward (+)" if self.direction > 0 else "<< Seek Backward (-)"
        self["direction_label"].setText(dir_text)
        if self.entered_digits:
            sign = "+" if self.direction > 0 else "-"
            self["input_display"].setText(f"{sign} {self.entered_digits} min")
        else:
            self["input_display"].setText("-- min")

    def key_digit(self, digit):
        if digit == "0" and not self.entered_digits:
            return
        if len(self.entered_digits) < 4:
            self.entered_digits += digit
            self.update_display()

    def set_direction_forward(self):
        self.direction = 1
        self.update_display()

    def set_direction_backward(self):
        self.direction = -1
        self.update_display()

    def toggle_direction(self):
        self.direction = -self.direction
        self.update_display()

    def key_backspace(self):
        if self.entered_digits:
            self.entered_digits = self.entered_digits[:-1]
            self.update_display()

    def key_clear(self):
        self.entered_digits = ""
        self.update_display()

    def key_ok(self):
        if self.entered_digits and int(self.entered_digits) > 0:
            self.close((self.direction, int(self.entered_digits)))
        else:
            self.close(None)

    def key_cancel(self):
        self.close(None)


INFOBAR_SKIN_MODERN = """
    <screen name="LukaConnectPlayer" position="0,740" size="1920,340" zPosition="150" backgroundColor="#ff000000" flags="wfNoBorder">
        <!-- Modern Card Bottom Panel -->
        <eLabel position="10,5" size="1900,315" cornerRadius="30" zPosition="1" backgroundColor="#10808080" />
        <eLabel position="10,15" size="1900,305" cornerRadius="30" zPosition="2" backgroundColor="#10101010" />

        <!-- Mini Poster -->
        <eLabel position="48,23" size="194,289" backgroundColor="#151722" cornerRadius="20" zPosition="3" />
        <widget name="mini_poster" position="50,25" size="190,285" alphatest="blend" scale="1" cornerRadius="20" zPosition="4" />

        <!-- Title, Quality, Clock -->
        <widget name="title" position="260,25" size="1250,45" font="Regular;32" foregroundColor="#FFFFFF" transparent="1" noWrap="1" zPosition="8" />
        <widget name="time" position="1580,25" size="290,40" font="Regular;28" foregroundColor="#FFD700" halign="right" transparent="1" zPosition="8" />

        <!-- Stream Info 3D Badges -->
        <widget name="badge_quality" position="260,78" size="95,28" font="Regular;18" foregroundColor="{theme_hex}" backgroundColor="#181D26" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="8" />
        <widget name="badge_res" position="365,78" size="135,28" font="Regular;18" foregroundColor="#FFFFFF" backgroundColor="#181D26" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="8" />
        <widget name="badge_fps" position="510,78" size="90,28" font="Regular;18" foregroundColor="#76FF03" backgroundColor="#181D26" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="8" />
        <widget name="badge_vcodec" position="610,78" size="115,28" font="Regular;18" foregroundColor="#D0D8E5" backgroundColor="#181D26" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="8" />
        <widget name="badge_acodec" position="735,78" size="105,28" font="Regular;18" foregroundColor="#D0D8E5" backgroundColor="#181D26" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="8" />

        <!-- Progress Bar Row -->
        <widget name="position" position="260,126" size="120,32" font="Regular;24" foregroundColor="#EAEAEA" transparent="1" halign="left" valign="center" zPosition="8" />
        <eLabel position="388,136" size="1284,12" zPosition="5" backgroundColor="#808080" cornerRadius="6" />
        <eLabel position="390,138" size="1280,8" backgroundColor="#2A2A30" zPosition="6" cornerRadius="4" />
        <widget name="progress" position="390,138" size="1280,8" zPosition="8" transparent="0" backgroundColor="#2A2A30" foregroundColor="{theme_hex}" cornerRadius="4" />
        <widget name="knob" position="380,131" size="22,22" pixmap="{skin_dir}/knob.png" alphatest="blend" zPosition="12" transparent="1" />
        <widget name="duration" position="1685,126" size="185,32" font="Regular;24" foregroundColor="#EAEAEA" transparent="1" halign="right" valign="center" zPosition="8" />

        <!-- Color Keys Row -->
        <ePixmap pixmap="{skin_dir}/red_key.png" position="260,185" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_red" position="295,185" size="160,28" font="Regular;20" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/green_key.png" position="500,185" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_green" position="535,185" size="200,28" font="Regular;20" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/yellow_key.png" position="780,185" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_yellow" position="815,185" size="200,28" font="Regular;20" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/blue_key.png" position="1060,185" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_blue" position="1095,185" size="160,28" font="Regular;20" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <!-- SubsSupportPro Downloader Button Badge (SUBTITLE key) -->
        <eLabel position="1285,179" size="460,40" backgroundColor="#181D26" cornerRadius="8" zPosition="7" />
        <widget name="key_subtitle" position="1295,185" size="440,28" font="Regular;20" foregroundColor="{theme_hex}" halign="center" valign="center" transparent="1" zPosition="8" />

        <!-- Status / Pause Icon -->
        <widget name="status_icon" position="1780,180" size="36,36" pixmap="{skin_dir}/icon_play.png" alphatest="blend" transparent="1" zPosition="8" />

        <!-- Status & Player Controls Hints -->
        <widget name="status" position="260,232" size="1600,34" font="Regular;22" foregroundColor="#AAAAAA" transparent="1" zPosition="8" />
        <widget name="player_controls" position="260,270" size="1600,32" font="Regular;20" foregroundColor="#DDDDDD" transparent="1" zPosition="8" />
    </screen>
"""

INFOBAR_SKIN_NETFLIX = """
    <screen name="LukaConnectPlayer" position="0,740" size="1920,340" zPosition="150" backgroundColor="#ff000000" flags="wfNoBorder">
        <!-- Netflix Cinema Matte Gradient Bar -->
        <eLabel position="0,35" size="1920,305" zPosition="1" backgroundColor="#1808080A" />
        <eLabel position="0,35" size="1920,4" zPosition="2" backgroundColor="#E50914" />

        <!-- Compact Vertical Poster -->
        <eLabel position="52,58" size="154,228" backgroundColor="#141414" cornerRadius="8" zPosition="3" />
        <widget name="mini_poster" position="54,60" size="150,224" alphatest="blend" scale="1" cornerRadius="8" zPosition="4" />

        <!-- Netflix Top Row: Bold Title + Live Clock -->
        <widget name="title" position="235,58" size="1320,48" font="Regular;36" foregroundColor="#FFFFFF" transparent="1" noWrap="1" zPosition="8" />
        <widget name="time" position="1600,64" size="265,36" font="Regular;26" foregroundColor="#CCCCCC" halign="right" transparent="1" zPosition="8" />

        <!-- Netflix Clean Outlined Metadata Badges -->
        <widget name="badge_quality" position="235,112" size="88,28" font="Regular;18" foregroundColor="#FFFFFF" backgroundColor="#E50914" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="4" />
        <widget name="badge_res" position="333,112" size="135,28" font="Regular;18" foregroundColor="#E5E5E5" backgroundColor="#242424" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="4" />
        <widget name="badge_fps" position="478,112" size="90,28" font="Regular;18" foregroundColor="#E5E5E5" backgroundColor="#242424" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="4" />
        <widget name="badge_vcodec" position="578,112" size="115,28" font="Regular;18" foregroundColor="#E5E5E5" backgroundColor="#242424" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="4" />
        <widget name="badge_acodec" position="703,112" size="105,28" font="Regular;18" foregroundColor="#E5E5E5" backgroundColor="#242424" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="4" />
        <widget name="status" position="835,110" size="1030,32" font="Regular;22" foregroundColor="#B3B3B3" halign="right" transparent="1" zPosition="8" />

        <!-- Signature Netflix Red Scrubber Row -->
        <widget name="position" position="235,162" size="125,32" font="Regular;24" foregroundColor="#FFFFFF" transparent="1" halign="left" valign="center" zPosition="8" />
        <eLabel position="370,174" size="1350,8" backgroundColor="#4D4D4D" zPosition="6" cornerRadius="4" />
        <widget name="progress" position="370,174" size="1350,8" zPosition="8" transparent="0" backgroundColor="#4D4D4D" foregroundColor="#E50914" cornerRadius="4" />
        <widget name="knob" position="359,167" size="22,22" pixmap="{skin_dir}/knob.png" alphatest="blend" zPosition="12" transparent="1" />
        <widget name="duration" position="1735,162" size="130,32" font="Regular;24" foregroundColor="#B3B3B3" transparent="1" halign="right" valign="center" zPosition="8" />

        <!-- Netflix Minimal Action Bar -->
        <widget name="status_icon" position="235,214" size="36,36" pixmap="{skin_dir}/icon_play.png" alphatest="blend" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/red_key.png" position="300,218" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_red" position="335,218" size="130,28" font="Regular;20" foregroundColor="#E5E5E5" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/green_key.png" position="485,218" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_green" position="520,218" size="150,28" font="Regular;20" foregroundColor="#E5E5E5" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/yellow_key.png" position="695,218" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_yellow" position="730,218" size="160,28" font="Regular;20" foregroundColor="#E5E5E5" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/blue_key.png" position="915,218" size="28,28" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_blue" position="950,218" size="140,28" font="Regular;20" foregroundColor="#E5E5E5" transparent="1" zPosition="8" />

        <eLabel position="1410,212" size="455,40" backgroundColor="#242424" cornerRadius="6" zPosition="7" />
        <widget name="key_subtitle" position="1420,218" size="435,28" font="Regular;20" foregroundColor="#FFFFFF" halign="center" valign="center" transparent="1" zPosition="8" />

        <widget name="player_controls" position="235,274" size="1630,30" font="Regular;19" foregroundColor="#8C8C8C" transparent="1" zPosition="8" />
    </screen>
"""

INFOBAR_SKIN_MINIMAL = """
    <screen name="LukaConnectPlayer" position="0,740" size="1920,340" zPosition="150" backgroundColor="#ff000000" flags="wfNoBorder">
        <!-- Compact Floating Glass Pill -->
        <eLabel position="120,90" size="1680,225" cornerRadius="24" zPosition="1" backgroundColor="#18121622" />
        <eLabel position="120,90" size="1680,3" cornerRadius="2" zPosition="2" backgroundColor="{theme_hex}" />

        <!-- Compact Poster -->
        <eLabel position="148,112" size="124,180" backgroundColor="#151722" cornerRadius="12" zPosition="3" />
        <widget name="mini_poster" position="150,114" size="120,176" alphatest="blend" scale="1" cornerRadius="12" zPosition="4" />

        <!-- Title + Clock -->
        <widget name="title" position="295,110" size="960,40" font="Regular;30" foregroundColor="#FFFFFF" transparent="1" noWrap="1" zPosition="8" />
        <widget name="badge_quality" position="1265,116" size="78,26" font="Regular;17" foregroundColor="{theme_hex}" backgroundColor="#1E2534" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="6" />
        <widget name="badge_res" position="1350,116" size="120,26" font="Regular;17" foregroundColor="#FFFFFF" backgroundColor="#1E2534" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="6" />
        <widget name="badge_fps" position="1478,116" size="78,26" font="Regular;17" foregroundColor="#76FF03" backgroundColor="#1E2534" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="6" />
        <widget name="badge_vcodec" position="1564,116" size="95,26" font="Regular;17" foregroundColor="#D0D8E5" backgroundColor="#1E2534" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="6" />
        <widget name="badge_acodec" position="1667,116" size="95,26" font="Regular;17" foregroundColor="#D0D8E5" backgroundColor="#1E2534" transparent="0" halign="center" valign="center" zPosition="8" cornerRadius="6" />
        <widget name="time" position="1600,152" size="162,28" font="Regular;22" foregroundColor="#FFD700" halign="right" transparent="1" zPosition="8" />

        <!-- Sleek Progress Bar -->
        <widget name="position" position="295,164" size="115,30" font="Regular;22" foregroundColor="#EAEAEA" transparent="1" halign="left" valign="center" zPosition="8" />
        <eLabel position="420,176" size="1040,7" backgroundColor="#2C3446" zPosition="6" cornerRadius="4" />
        <widget name="progress" position="420,176" size="1040,7" zPosition="8" transparent="0" backgroundColor="#2C3446" foregroundColor="{theme_hex}" cornerRadius="4" />
        <widget name="knob" position="409,169" size="22,22" pixmap="{skin_dir}/knob.png" alphatest="blend" zPosition="12" transparent="1" />
        <widget name="duration" position="1472,164" size="120,30" font="Regular;22" foregroundColor="#CCCCCC" transparent="1" halign="right" valign="center" zPosition="8" />

        <!-- Compact Controls Row -->
        <widget name="status_icon" position="295,214" size="32,32" pixmap="{skin_dir}/icon_play.png" alphatest="blend" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/red_key.png" position="345,216" size="24,24" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_red" position="375,216" size="110,24" font="Regular;19" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/green_key.png" position="495,216" size="24,24" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_green" position="525,216" size="130,24" font="Regular;19" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/yellow_key.png" position="665,216" size="24,24" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_yellow" position="695,216" size="140,24" font="Regular;19" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <ePixmap pixmap="{skin_dir}/blue_key.png" position="845,216" size="24,24" alphatest="blend" transparent="1" zPosition="8" />
        <widget name="key_blue" position="875,216" size="120,24" font="Regular;19" foregroundColor="#FFFFFF" transparent="1" zPosition="8" />

        <eLabel position="1340,210" size="422,36" backgroundColor="#1E2534" cornerRadius="8" zPosition="7" />
        <widget name="key_subtitle" position="1348,214" size="406,28" font="Regular;19" foregroundColor="{theme_hex}" halign="center" valign="center" transparent="1" zPosition="8" />

        <widget name="status" position="295,264" size="650,28" font="Regular;19" foregroundColor="#AAAAAA" transparent="1" zPosition="8" />
        <widget name="player_controls" position="955,264" size="807,28" font="Regular;18" foregroundColor="#8E99AB" halign="right" transparent="1" zPosition="8" />
    </screen>
"""

INFOBAR_STYLE_LAYOUTS = {
    "modern": {
        "skin": INFOBAR_SKIN_MODERN,
        "track_x": 390,
        "track_w": 1280,
        "knob_y": 131,
        "poster_w": 190,
        "poster_h": 285,
    },
    "netflix": {
        "skin": INFOBAR_SKIN_NETFLIX,
        "track_x": 370,
        "track_w": 1350,
        "knob_y": 167,
        "poster_w": 150,
        "poster_h": 224,
    },
    "minimal": {
        "skin": INFOBAR_SKIN_MINIMAL,
        "track_x": 420,
        "track_w": 1040,
        "knob_y": 169,
        "poster_w": 120,
        "poster_h": 176,
    },
}


class LukaConnectPlayer(Screen):
    """
    Modern streaming player infobar supporting 3 selectable styles
    (Modern Card, Netflix Cinema, Compact Glass).
    Uses a bottom-anchored screen (zPosition=150, backgroundColor=#ff000000)
    and onFirstExecBegin + ServiceEventTracker so the infobar stays visible reliably.
    """
    skin = INFOBAR_SKIN_MODERN

    def __init__(self, session, stream_data, initial_variant=None):
        Screen.__init__(self, session)
        self.session = session
        self.infobar_style = get_infobar_style()
        self._layout = INFOBAR_STYLE_LAYOUTS.get(self.infobar_style, INFOBAR_STYLE_LAYOUTS["modern"])
        self.skin = get_adapted_skin(self._layout["skin"])

        self.stream_data = stream_data
        self.variants = stream_data.get("variants", [])
        self.subtitles = stream_data.get("subtitles", [])
        self.current_variant = initial_variant or (
            self.variants[0] if self.variants else None)
        self.current_url = (
            self.current_variant.get("play_url") or self.current_variant.get("url")
            if isinstance(self.current_variant, dict)
            else stream_data.get("master_url")
        )
        self.active_sub_url = None
        self.active_sub_path = None
        self.hls_proxy = None
        self.last_service = self.session.nav.getCurrentlyPlayingServiceReference()
        self.is_stopping = False
        self._switching_server = False
        self._audio_auto_selected = False

        # Setup Widgets
        self["title"] = Label(stream_data.get("title", "LukaConnect Video"))
        self["time"] = Label(time.strftime("%H:%M:%S"))
        self["position"] = Label("00:00:00")
        self["duration"] = Label("00:00:00")
        self["progress"] = ProgressBar()
        self["progress"].setValue(0)
        self["knob"] = Pixmap()
        self["mini_poster"] = Pixmap()
        self["status_icon"] = Pixmap()
        self["status"] = Label("Buffering...")
        self["player_controls"] = Label(
            "OK: InfoBar | MENU: Sub Style | INFO: Episodes | < >: Seek | STOP: Exit"
            if self.stream_data.get("media_type") == "tv"
            else "OK: InfoBar | MENU: Sub Style | SUB: SubsPro | < >: Quick Seek | STOP: Exit"
        )

        # Badges
        self["badge_quality"] = Label("Auto")
        self["badge_res"] = Label("...")
        self["badge_fps"] = Label("")
        self["badge_vcodec"] = Label("")
        self["badge_acodec"] = Label("")

        # Buttons
        self["key_red"] = Label("Stop")
        self["key_green"] = Label("Quality")
        self["key_yellow"] = Label("Subtitles")
        self["key_blue"] = Label("Audio")
        self["key_subtitle"] = Label("SUB: SubsSupportPro Downloader")

        # Overlay dialog for SRT subtitles (hidden until a subtitle track is selected)
        self.sub_overlay = self.session.instantiateDialog(
            LukaConnectSubtitleOverlay)
        self.sub_overlay.hide()

        # Optional movie logo overlay shown alongside the infobar
        self.show_logo_enabled = get_show_logo()
        self.logo_overlay = None
        if self.show_logo_enabled:
            self.logo_overlay = self.session.instantiateDialog(
                LukaConnectLogoOverlay, position=get_logo_position())
            self.logo_overlay.hide()

        # Timers
        self.poll_timer = eTimer()
        self.poll_timer.callback.append(self.update_playback_info)

        self.hide_timer = eTimer()
        self.hide_timer.callback.append(self.hide_infobar)
        self.is_infobar_visible = True

        self.is_paused = False
        self.last_pts = 0
        self._last_toggle_ts = 0.0
        self.picload = ePicLoad()
        self.picload.PictureData.get().append(self._on_poster_decoded)

        # Actions (with Stop, Play/Pause, Quick Seek, and 0-9 Jump as in MyStreamer)
        # Note: Do NOT include InfobarShowHideActions alongside OkCancelActions,
        # because both bind KEY_OK and would toggle show+hide within 1ms!
        self["actions"] = ActionMap([
            "OkCancelActions",
            "ColorActions",
            "DirectionActions",
            "NumberActions",
            "InfobarActions",
            "InfobarSeekActions",
            "InfobarSubtitleActions",
            "MenuActions",
            "EPGSelectActions",
        ], {
            "ok": self.toggle_infobar,
            "cancel": self.exit_player,
            "stop": self.exit_player,
            "red": self.exit_player,
            "green": self.open_quality_selector,
            "yellow": self.open_subtitle_selector,
            "blue": self.audioSelection,
            "menu": self.open_instant_sub_style,
            "info": self.open_episode_selector,
            "subtitleSelection": self.open_subssupportpro_downloader,
            "subtitles": self.open_subssupportpro_downloader,
            "playpauseService": self.toggle_play_pause,
            "pauseService": self.pause_playback,
            "unPauseService": self.resume_playback,
            "seekFwd": self.seek_fwd,
            "seekBack": self.seek_back,
            "left": self.open_quick_seek_left,
            "right": self.open_quick_seek_right,
            "up": self.seek_fwd_large,
            "down": self.seek_back_large,
            "0": self.seek_to_start,
            "1": lambda: self.jump_time(1),
            "2": lambda: self.jump_time(2),
            "3": lambda: self.jump_time(3),
            "4": lambda: self.jump_time(4),
            "5": lambda: self.jump_time(5),
            "6": lambda: self.jump_time(6),
            "7": lambda: self.jump_time(7),
            "8": lambda: self.jump_time(8),
            "9": lambda: self.jump_time(9),
        }, -1)

        self.__event_tracker = ServiceEventTracker(screen=self, eventmap={
            iPlayableService.evStart: self._on_service_start,
        })

        self.onFirstExecBegin.append(self.start_playback)
        self.onClose.append(self.cleanup)

    def _try_auto_select_audio(self, service=None):
        if self._audio_auto_selected:
            return
        svc = service or self.session.nav.getCurrentService()
        pref_audio = self.stream_data.get("audio_lang") or get_audio_lang()
        if auto_select_preferred_audio(svc, pref_audio):
            self._audio_auto_selected = True

    def _on_service_start(self):
        if not self.is_stopping:
            self.show_infobar(5000)
            self._try_auto_select_audio()

    def audioSelection(self):
        try:
            from Screens.AudioSelection import AudioSelection
            self.session.open(AudioSelection, self)
        except Exception:
            pass

    def start_playback(self, resume_pts=0):
        if not self.current_url:
            return
        self._audio_auto_selected = False

        # Route playback through the local HLS proxy so every sub-playlist and
        # disguised segment receives the required JWT ?token= and Referer/Origin headers.
        headers = dict(self.stream_data.get("headers", {}))
        if isinstance(self.current_variant, dict) and isinstance(self.current_variant.get("headers"), dict):
            headers.update(self.current_variant["headers"])
        token = self.stream_data.get("token", "")
        pref_audio = self.stream_data.get("audio_lang") or get_audio_lang()
        prefetched = extract_prefetched_playlists(self.stream_data)
        play_url = None
        try:
            if self.hls_proxy is None:
                self.hls_proxy = LocalHLSProxy(
                    headers=headers, token=token, prefetched_playlists=prefetched, audio_lang=pref_audio
                )
                self.hls_proxy.start()
            else:
                self.hls_proxy.update(
                    headers=headers, token=token, prefetched_playlists=prefetched, audio_lang=pref_audio
                )
            play_url = self.hls_proxy.get_playlist_url(self.current_url)
        except Exception as e:
            log_info("LocalHLSProxy unavailable (%s), falling back to direct URL", e)

        if not play_url:
            ua = headers.get("User-Agent", "Mozilla/5.0")
            ref = headers.get("Referer", "https://vsembed.ru/")
            orig = headers.get("Origin", "https://vsembed.ru")
            play_url = f"{self.current_url}#User-Agent={urllib.parse.quote(ua)}&Referer={urllib.parse.quote(ref)}&Origin={urllib.parse.quote(orig)}"

        log_info("Starting playback: %s (url: %s)", self.stream_data.get("title", "LukaConnect"), play_url)

        sref = eServiceReference(4097, 0, play_url)
        sref.setName(self.stream_data.get("title", "LukaConnect"))
        self.session.nav.playService(sref)

        # Update initial badge
        if self.current_variant:
            lbl = self.current_variant.get(
                "resolution") or self.current_variant.get("label", "Stream")
            self["badge_quality"].setText(lbl.split()[0])
        else:
            self["badge_quality"].setText("Auto")

        # Load movie poster thumbnail asynchronously (prefer vertical poster over backdrop)
        poster_url = self.stream_data.get("poster") or self.stream_data.get("backdrop")
        if poster_url:
            download_image_async(poster_url, self._on_poster_downloaded)

        # Load movie logo asynchronously if enabled in settings (non-blocking TMDb lookup)
        if self.show_logo_enabled and self.logo_overlay:
            load_stream_logo_async(
                self.stream_data,
                self._on_logo_downloaded,
                is_stopping_fn=lambda: self.is_stopping,
            )

        self.poll_timer.start(1000)
        self.show_infobar(5000)

        if resume_pts > 0:
            def _seek_resume():
                self.do_seek(resume_pts)
            eTimer.singleShot(1500, _seek_resume)

    def _on_logo_downloaded(self, local_path):
        if not self.is_stopping and local_path and os.path.exists(local_path) and self.logo_overlay:
            self.logo_overlay.load_logo_file(local_path)
            if self.is_infobar_visible:
                self.logo_overlay.show()

    def _on_poster_downloaded(self, local_path):
        if local_path and os.path.exists(local_path):
            try:
                target_w = scale_coord(self._layout["poster_w"])
                target_h = scale_coord(self._layout["poster_h"])
                self.picload.setPara((target_w, target_h, 1, 1, 0, 1, "#00000000"))
                self.picload.startDecode(local_path)
            except Exception:
                try:
                    self["mini_poster"].instance.setPixmap(loadPNG(local_path))
                except Exception:
                    pass

    def _on_poster_decoded(self, picInfo=None):
        try:
            ptr = self.picload.getData()
            if ptr and getattr(self["mini_poster"], "instance", None):
                self["mini_poster"].instance.setPixmap(ptr)
        except Exception:
            pass

    def update_playback_info(self):
        self["time"].setText(time.strftime("%H:%M:%S"))
        service = self.session.nav.getCurrentService()
        if not service:
            return

        seek = service.seek()
        if seek:
            pos = seek.getPlayPosition()
            dur = seek.getLength()
            if pos and dur and len(pos) == 2 and len(dur) == 2 and not pos[0] and not dur[0] and dur[1] > 0:
                cur_sec = pos[1] // 90000
                tot_sec = dur[1] // 90000
                self.last_pts = cur_sec

                cur_str = time.strftime("%H:%M:%S", time.gmtime(cur_sec))
                tot_str = time.strftime("%H:%M:%S", time.gmtime(tot_sec))
                self["position"].setText(cur_str)
                self["duration"].setText(tot_str)

                pct = int((cur_sec * 100) / tot_sec) if tot_sec else 0
                self["progress"].setValue(pct)

                # Move Knob smoothly according to active infobar style layout
                track_x = self._layout["track_x"]
                track_w = self._layout["track_w"]
                knob_y = self._layout["knob_y"]
                knob_x = track_x + int((cur_sec * track_w) // tot_sec) - 11
                knob_x = max(track_x - 11, min(track_x + track_w - 11, knob_x))
                if getattr(self["knob"], "instance", None):
                    self["knob"].instance.move(scale_point(knob_x, knob_y))

                if cur_sec > 0 and not self.is_paused and self["status"].getText() == "Buffering...":
                    if self.stream_data.get("media_type") == "tv":
                        self["status"].setText("Playing | INFO: Episodes | MENU: Sub Style | STOP: Exit")
                    else:
                        self["status"].setText("Playing | MENU: Sub Style | < >: Quick Seek | STOP: Exit")

                # Update subtitle overlay pts (ms)
                if self.sub_overlay:
                    self.sub_overlay.update_pts(cur_sec * 1000)

        # Service Information (Resolution, FPS, Codecs)
        info = service.info()
        if info:
            w = info.getInfo(iServiceInformation.sVideoWidth)
            h = info.getInfo(iServiceInformation.sVideoHeight)
            if w > 0 and h > 0:
                prog = "p" if info.getInfo(
                    iServiceInformation.sProgressive) == 1 else "i"
                self["badge_res"].setText(f"{w}x{h}{prog}")

            fps_raw = info.getInfo(iServiceInformation.sFrameRate)
            if fps_raw > 0:
                fps = round(fps_raw / 1000, 2)
                self["badge_fps"].setText(f"{fps} fps")

            v_type = info.getInfo(iServiceInformation.sVideoType)
            v_codec = CODEC_DATA.get(v_type, "")
            if v_codec:
                self["badge_vcodec"].setText(v_codec)

            self._try_auto_select_audio(service)
            audio = service.audioTracks()
            if audio and audio.getCurrentTrack() > -1:
                track = audio.getTrackInfo(audio.getCurrentTrack())
                if track:
                    a_name = track.getDescription() or "Audio"
                    self["badge_acodec"].setText(a_name.split()[0])

    def toggle_play_pause(self):
        if self.is_paused:
            self.resume_playback()
        else:
            self.pause_playback()

    def pause_playback(self):
        service = self.session.nav.getCurrentService()
        pauseable = service and service.pause()
        if not pauseable:
            return
        pauseable.pause()
        self.is_paused = True
        icon_path = os.path.join(SKIN_DIR, "icon_pause.png")
        if os.path.exists(icon_path) and getattr(self["status_icon"], "instance", None):
            self["status_icon"].instance.setPixmap(loadPNG(icon_path))
        self["status"].setText("Paused")
        self["player_controls"].setText("Resume: Play/Pause   |   STOP/RED: Exit")
        self.show_infobar(0)

    def resume_playback(self):
        service = self.session.nav.getCurrentService()
        pauseable = service and service.pause()
        if not pauseable:
            return
        if self.is_paused:
            pauseable.unpause()
            self.is_paused = False
            icon_path = os.path.join(SKIN_DIR, "icon_play.png")
            if os.path.exists(icon_path) and getattr(self["status_icon"], "instance", None):
                self["status_icon"].instance.setPixmap(loadPNG(icon_path))
            self["status"].setText("Playing")
            self["player_controls"].setText(
                "OK: InfoBar   |   < >: Quick Seek   |   0-9: Jump   |   Play/Pause: Toggle   |   STOP/RED: Exit")
            self.show_infobar(5000)

    def open_quick_seek_right(self):
        self.session.openWithCallback(
            self.on_seek_dialog_closed, LukaConnectQuickSeekDialog, initial_direction=1)

    def open_quick_seek_left(self):
        self.session.openWithCallback(
            self.on_seek_dialog_closed, LukaConnectQuickSeekDialog, initial_direction=-1)

    def on_seek_dialog_closed(self, result):
        if not result:
            return
        direction, minutes = result
        if minutes > 0:
            self.jump_time(direction * minutes)

    def seek_to_start(self):
        self.show_infobar(5000)
        service = self.session.nav.getCurrentService()
        seek = service and service.seek()
        if seek:
            seek.seekTo(0)
            self.last_pts = 0
            self["status"].setText("Seek to 00:00:00 (Start)")
            self.update_playback_info()

    def jump_time(self, minutes):
        self.show_infobar(5000)
        pts_jump = minutes * 60 * 90000
        service = self.session.nav.getCurrentService()
        seek = service and service.seek()
        if seek:
            length = seek.getLength()
            position = seek.getPlayPosition()
            if position and length and not position[0] and not length[0] and length[1] > 0:
                target = max(0, min(position[1] + pts_jump, length[1]))
                seek.seekTo(target)
                dir_str = "forward" if minutes > 0 else "backward"
                self["status"].setText(f"Jumped {dir_str} {abs(minutes)} min")
                self.update_playback_info()

    def do_seek(self, sec, label=None):
        service = self.session.nav.getCurrentService()
        seek = service and service.seek()
        if seek:
            length = seek.getLength()
            target_pts = max(0, int(sec) * 90000)
            if length and not length[0] and length[1] > 0:
                target_pts = min(target_pts, length[1])
            seek.seekTo(target_pts)
            if label:
                self["status"].setText(label)
            self.show_infobar(5000)
            self.update_playback_info()

    def seek_fwd(self):
        self.do_seek(self.last_pts + 15, "Seek forward +15s")

    def seek_back(self):
        self.do_seek(max(0, self.last_pts - 15), "Seek backward -15s")

    def seek_fwd_large(self):
        self.do_seek(self.last_pts + 60, "Seek forward +1 min")

    def seek_back_large(self):
        self.do_seek(max(0, self.last_pts - 60), "Seek backward -1 min")

    def open_quality_selector(self):
        """Open quality options popup (Green Key)."""
        self.session.openWithCallback(
            self._on_quality_selected,
            LukaConnectQualityDialog,
            self.variants,
            self.current_url
        )

    def _on_quality_selected(self, result):
        if not result:
            return
        action = "stream"
        variant = result
        if isinstance(result, tuple) and len(result) == 2:
            action, variant = result
        if not isinstance(variant, dict):
            return
        if action == "download":
            from .download_manager import DownloadEngine, LukaConnectDownloadManagerScreen
            title = self.stream_data.get("title", "LukaConnect Video")
            q_lbl = variant.get("resolution") or variant.get("label", "")
            dl_title = f"{title} [{q_lbl}]" if q_lbl else title
            DownloadEngine.add_job(
                variant.get("url"),
                dl_title,
                headers=self.stream_data.get("headers", {}),
                token=self.stream_data.get("token", ""),
                auto_start=True,
            )
            self.session.open(LukaConnectDownloadManagerScreen)
            return

        target_url = variant.get("play_url") or variant.get("url")
        if target_url != self.current_url:
            self.current_variant = variant
            self.current_url = target_url
            resume_time = self.last_pts
            self.session.nav.stopService()
            self.start_playback(resume_pts=resume_time)

    def open_episode_selector(self):
        """Open TV episode picker with HD episode backdrops."""
        if self.stream_data.get("media_type") != "tv" or not self.stream_data.get("media_id"):
            return
        self.session.openWithCallback(
            self._on_episode_selected,
            LukaConnectEpisodeDialog,
            self.stream_data["media_id"],
            current_season=self.stream_data.get("season") or 1,
            current_episode=self.stream_data.get("episode") or 1,
            show_title=self.stream_data.get("title", ""),
            episodes=self.stream_data.get("season_episodes"),
        )

    def _on_episode_selected(self, result):
        if not result:
            return
        season_num, ep_num, ep_dict = result
        self._switch_to_episode(season_num, ep_num, ep_dict)

    def _switch_to_episode(self, target_season, target_episode, ep_dict=None):
        if self._switching_server or self.is_stopping:
            return
        media_id = self.stream_data.get("media_id")
        if not media_id:
            return
        self._switching_server = True
        se_msg = f"S{int(target_season or 1):02d}E{int(target_episode):02d}"
        self["status"].setText(f"Loading {se_msg}...")
        self.show_infobar(0)

        def _worker():
            new_data = None
            err = None
            try:
                from .vsembed_resolver import resolve_vsembed
                pref_server, pref_host = get_effective_stream_target()
                new_data = resolve_vsembed(
                    media_id,
                    media_type="tv",
                    season=target_season,
                    episode=target_episode,
                    server=pref_server,
                    host=pref_host,
                    audio_lang=get_audio_lang(),
                )
            except Exception as e:
                err = str(e)

            def _done():
                self._switching_server = False
                if self.is_stopping:
                    return
                if err or not new_data or not new_data.get("master_url"):
                    self["status"].setText("Episode load failed")
                    self.session.open(
                        MessageBox,
                        f"Could not load {se_msg}:\n{err or 'No working stream returned.'}",
                        MessageBox.TYPE_WARNING,
                        timeout=5,
                    )
                    return

                for k in ("poster", "backdrop", "logo", "season_episodes"):
                    if self.stream_data.get(k) and not new_data.get(k):
                        new_data[k] = self.stream_data[k]
                base_title = re.sub(r"\s+S\d+E\d+\b", "", self.stream_data.get("title") or new_data.get("title") or "TV Show", flags=re.IGNORECASE).strip()
                new_data["title"] = f"{base_title} {se_msg}"
                self["title"].setText(new_data["title"])
                if isinstance(ep_dict, dict) and ep_dict.get("still_url"):
                    new_data["backdrop"] = ep_dict["still_url"]
                new_data["season"] = target_season
                new_data["episode"] = target_episode

                self.stream_data = new_data
                self.variants = new_data.get("variants", [])
                if new_data.get("subtitles"):
                    self.subtitles = new_data["subtitles"]
                self.current_variant = self.variants[0] if self.variants else None
                self.current_url = (
                    self.current_variant.get("play_url") or self.current_variant.get("url")
                    if isinstance(self.current_variant, dict)
                    else new_data.get("master_url")
                )
                self["status"].setText("Buffering...")
                self.session.nav.stopService()
                self.start_playback(resume_pts=0)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def open_subtitle_selector(self):
        """Open subtitles popup (Yellow Key)."""
        self.session.openWithCallback(
            self._on_subtitle_selected,
            LukaConnectSubtitleDialog,
            self.subtitles,
            self.active_sub_url,
            imdb_id=self.stream_data.get("imdb_id", ""),
            season=self.stream_data.get("season"),
            episode=self.stream_data.get("episode"),
        )

    def open_subssupportpro_downloader(self):
        """Launch SubsSupportPro downloader to search and load an external subtitle."""
        if not SUBSSUPPORTPRO_INSTALLED:
            self.session.open(
                MessageBox,
                "SubsSupportPro plugin is not installed.",
                MessageBox.TYPE_WARNING,
                timeout=5,
            )
            return

        search_title = (self.stream_data.get("title") or "").strip()
        titles_to_search = [search_title] if search_title else []

        def _on_subs_downloaded(srt_path=None):
            if srt_path and os.path.exists(srt_path):
                log_info("[SUBS] Selected SubsSupportPro subtitle: %s", srt_path)
                self.active_sub_url = srt_path
                self.active_sub_path = srt_path
                if self.sub_overlay:
                    self.sub_overlay.set_srt_file(srt_path)
                    log_info("[SUBS] Loaded %d cues from SubsSupportPro file %s", len(self.sub_overlay.sub_entries), srt_path)
                    if self.is_infobar_visible and not self.is_paused:
                        self.hide_infobar()
                    else:
                        self.sub_overlay.set_suppressed(self.is_infobar_visible)
                self["status"].setText(f"Subtitle loaded: {os.path.basename(srt_path)}")

        try:
            settings = initSubsProSettings().search
            self.session.openWithCallback(
                _on_subs_downloaded,
                SubsProSearch,
                E2SubsSeeker(self.session, settings),
                settings,
                None,
                titles_to_search,
                True,
                False,
            )
        except Exception as e:
            print("[LukaConnect] Error launching SubsSupportPro:", e)
            self.session.open(
                MessageBox,
                f"Failed to open SubsSupportPro:\n{e}",
                MessageBox.TYPE_ERROR,
                timeout=5,
            )

    def open_instant_sub_style(self):
        """Open live instant subtitle customization dialog (MENU key or Subtitle menu)."""
        if self.is_infobar_visible and not self.is_paused:
            self.hide_infobar()
        self.session.open(LukaConnectInstantSubStyleDialog, sub_overlay=self.sub_overlay)

    def _on_subtitle_selected(self, sub_item):
        if sub_item == "SUB_STYLE":
            self.open_instant_sub_style()
            return

        if sub_item == "SUBSSUPPORTPRO":
            log_info("[SUBS] User selected SubsSupportPro downloader from subtitle dialog")
            self.open_subssupportpro_downloader()
            return

        if sub_item == "OFF":
            log_info("[SUBS] User disabled subtitles")
            self.active_sub_url = None
            if self.sub_overlay:
                self.sub_overlay.set_srt_file(None)
                self.sub_overlay.set_suppressed(False)
                self.sub_overlay.hide()
            return

        if sub_item and isinstance(sub_item, dict):
            url = sub_item.get("url")
            sub_lang = sub_item.get("language", "")
            sub_name = sub_item.get("name", "Subtitle")
            log_info("[SUBS] Selected subtitle: lang=%s, name='%s', url=%s", sub_lang, sub_name, url)
            if url:
                self.active_sub_url = url
                sub_fmt = str(sub_item.get("format") or "srt").strip().lower().lstrip(".")
                if sub_fmt not in ("srt", "ass", "ssa", "sub", "vtt"):
                    sub_fmt = "srt"
                local_path = f"/tmp/lukaconnect_sub.{sub_fmt}"
                try:
                    req = urllib.request.Request(
                        url,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                            "X-User-Agent": "trailers.to-UA",
                            "Accept-Encoding": "gzip, deflate",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        raw = resp.read()
                    if raw[:2] == b"\x1f\x8b":
                        try:
                            raw = zlib.decompress(raw, 16 + zlib.MAX_WBITS)
                        except Exception:
                            pass
                    with open(local_path, "wb") as f:
                        f.write(raw)
                    log_info("[SUBS] Downloaded subtitle (%d bytes) -> %s", len(raw), local_path)
                    if self.sub_overlay:
                        self.sub_overlay.set_srt_file(local_path, lang_code=sub_lang)
                        log_info("[SUBS] Loaded %d subtitle cues for [%s] %s", len(self.sub_overlay.sub_entries), sub_lang, sub_name)
                        if self.is_infobar_visible and not self.is_paused:
                            self.hide_infobar()
                        else:
                            self.sub_overlay.set_suppressed(self.is_infobar_visible)
                except Exception as e:
                    log_warn("[SUBS] Download sub error for %s: %s", url, e)

    def toggle_infobar(self):
        now = time.monotonic()
        if now - self._last_toggle_ts < 0.25:
            return
        self._last_toggle_ts = now
        if self.is_infobar_visible:
            self.hide_infobar()
        else:
            self.show_infobar(5000)

    def show_infobar(self, timeout=5000):
        self.hide_timer.stop()
        # Temporarily hide subtitle overlay while infobar is visible
        if getattr(self, "sub_overlay", None):
            self.sub_overlay.set_suppressed(True)
        self.show()
        self.is_infobar_visible = True
        if getattr(self, "logo_overlay", None) and self.logo_overlay.has_logo:
            self.logo_overlay.show()
        if timeout > 0:
            self.hide_timer.start(timeout, True)

    def hide_infobar(self):
        self.hide_timer.stop()
        if not self.is_paused:
            self.hide()
            self.is_infobar_visible = False
            if getattr(self, "logo_overlay", None):
                self.logo_overlay.hide()
            # Restore subtitle overlay once infobar disappears
            if getattr(self, "sub_overlay", None) and self.active_sub_url:
                self.sub_overlay.set_suppressed(False)

    def exit_player(self):
        if self.is_stopping:
            return
        self.is_stopping = True
        self.session.nav.stopService()
        if self.last_service:
            try:
                self.session.nav.playService(self.last_service)
            except Exception:
                pass
        self.close()

    def cleanup(self):
        self.poll_timer.stop()
        self.hide_timer.stop()
        if self.hls_proxy:
            self.hls_proxy.stop()
            self.hls_proxy = None
        if getattr(self, "logo_overlay", None):
            try:
                self.logo_overlay.hide()
                if hasattr(self.session, "deleteDialog"):
                    self.session.deleteDialog(self.logo_overlay)
                else:
                    self.logo_overlay.close()
            except Exception:
                pass
            self.logo_overlay = None
        if self.sub_overlay:
            try:
                self.sub_overlay._restore_arabic_savior_font()
                self.sub_overlay.timer.stop()
                self.sub_overlay.hide()
                if hasattr(self.session, "deleteDialog"):
                    self.session.deleteDialog(self.sub_overlay)
                else:
                    self.sub_overlay.close()
            except Exception:
                pass
            self.sub_overlay = None
