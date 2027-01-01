# -*- coding: utf-8 -*-
"""
modern_player.py - Interactive Kanasa-style Modern Player for LukaConnect.
Supports remote arrow navigation across 3 focus areas:
  centre (play/pause circle) -> timeline (scrubbing progress bar)
  -> buttons (Back, Subtitles, Audio, Quality, SubsPro, Sub Style, Quick Seek).
Matches active LukaConnect skin background & theme colors cleanly and adapts to FHD/WQHD.
Compatible with Python 3.8+ / Cython 3.0.
"""

import os
import re
import threading
import time
import urllib.parse
import urllib.request
import zlib

try:
    from enigma import (  # type: ignore
        eServiceReference,
        eTimer,
        gRGB,
        iPlayableService,
        iServiceInformation,
    )
    from Components.ActionMap import ActionMap
    from Components.Label import Label
    from Components.Pixmap import Pixmap
    from Components.ServiceEventTracker import ServiceEventTracker
    from Screens.MessageBox import MessageBox
    from Screens.Screen import Screen
    ENIGMA_AVAILABLE = True
except ImportError:
    ENIGMA_AVAILABLE = False
    eServiceReference = None
    eTimer = None
    gRGB = None
    iPlayableService = None
    iServiceInformation = None
    ActionMap = object
    Label = object
    Pixmap = object
    ServiceEventTracker = object
    MessageBox = object
    Screen = object

try:
    from skin import parseColor  # type: ignore
except ImportError:
    parseColor = None

from .hls_proxy import LocalHLSProxy
from .logger import log_info, log_warn
from .res_utils import (
    get_adapted_skin,
    get_audio_lang,
    get_bg_palette,
    get_effective_stream_target,
    get_logo_position,
    get_show_logo,
    get_stream_server_label,
    get_theme_hex,
    scale_point,
    scale_size,
)


# ---------------------------------------------------------------------------
# Pure-Python Focus Geometry, Dynamic Skin Colors & Navigation (unit-testable)
# ---------------------------------------------------------------------------

AREAS = ("centre", "timeline", "buttons")

TITLE_X, TITLE_Y, TITLE_H = 52, 750, 52
TRACK_X, TRACK_W, TRACK_Y, TRACK_H = 200, 1520, 893, 8
HEAD_W, HEAD_H, HEAD_Y = 10, 26, 884
RING_X, RING_W, RING_Y0, RING_Y1, RING_T = 42, 1836, 864, 930, 3
BUTTON_Y, BUTTON_H = 954, 68

BUTTON_ORDER = ("seek_back", "subtitles", "audio", "quality", "subspro", "substyle", "seek_fwd")
BUTTON_DEFS = {
    "seek_back": {"x": 200,  "w": 175, "label": "Seek -",    "icon": "pill_prev_player.png"},
    "subtitles": {"x": 395,  "w": 220, "label": "Subtitles", "icon": "pill_list_player.png"},
    "audio":     {"x": 635,  "w": 185, "label": "Audio",     "icon": "pill_audio_player.png"},
    "quality":   {"x": 840,  "w": 200, "label": "Quality",   "icon": "pill_quality_player.png"},
    "subspro":   {"x": 1060, "w": 210, "label": "SubsPro",   "icon": "pill_subspro_player.png"},
    "substyle":  {"x": 1290, "w": 225, "label": "Sub Style", "icon": "pill_style_player.png"},
    "seek_fwd":  {"x": 1535, "w": 185, "label": "Seek +",    "icon": "pill_next_player.png"},
}


def get_modern_colors(bg_palette=None, accent_hex=None):
    """Derives skin-matched Modern Player colors from active bg_color & theme accent."""
    pal = bg_palette if isinstance(bg_palette, dict) else get_bg_palette()
    accent = accent_hex or get_theme_hex()

    raw_bg = str(pal.get("bg") or "#10121A").lstrip("#")
    if len(raw_bg) == 8:
        raw_bg = raw_bg[2:]
    card_bg = str(pal.get("card") or "#151722")
    header_bg = str(pal.get("header") or "#181D26")

    # Lighten header color subtly for the unfilled timeline track so it blends cleanly
    raw_hdr = header_bg.lstrip("#")
    if len(raw_hdr) == 8:
        raw_hdr = raw_hdr[2:]
    try:
        r = min(255, int(raw_hdr[0:2], 16) + 38)
        g = min(255, int(raw_hdr[2:4], 16) + 38)
        b = min(255, int(raw_hdr[4:6], 16) + 38)
        track_bg = f"#{r:02X}{g:02X}{b:02X}"
    except Exception:
        track_bg = "#3A3F4C"

    return {
        "panel_bg": f"#22{raw_bg}",
        "card_bg": card_bg,
        "header_bg": header_bg,
        "track_bg": track_bg,
        "accent": accent,
    }


class ModernPlayerNav:
    """
    Remote focus controller walking top-to-bottom across:
      centre -> timeline -> buttons
    Starts on 'timeline'; moving DOWN focuses 'subtitles' by default so
    LEFT reaches 'back' and RIGHT steps one-by-one across all options.
    """

    def __init__(self, buttons=BUTTON_ORDER):
        self.names = list(buttons)
        self.area = "timeline"
        self.button = self.names.index("subtitles") if "subtitles" in self.names else 0

    @property
    def current_button(self):
        if self.names and 0 <= self.button < len(self.names):
            return self.names[self.button]
        return None

    def reset_to_timeline(self):
        self.area = "timeline"

    def key(self, name):
        """Returns an action string, or None when only focus moved."""
        if name in ("up", "down"):
            delta = 1 if name == "down" else -1
            idx = max(0, min(len(AREAS) - 1, AREAS.index(self.area) + delta))
            self.area = AREAS[idx]
            return None

        if self.area == "buttons":
            if name in ("left", "right") and self.names:
                delta = 1 if name == "right" else -1
                self.button = max(0, min(len(self.names) - 1, self.button + delta))
                return None
            if name == "ok":
                return self.current_button
            return None

        if self.area == "timeline":
            if name == "left":
                return "timeline_back"
            if name == "right":
                return "timeline_fwd"
            if name == "ok":
                return "toggle"
            return None

        if self.area == "centre":
            return "toggle" if name == "ok" else None

        return None


def back_action(bar_on):
    """EXIT hides the overlay bar first; a second EXIT stops and exits the player."""
    return "hide" if bar_on else "exit"


def compute_progress_geometry(cur_sec, tot_sec):
    """Returns (fill_w, head_x) in FHD coordinates for the timeline bar & short knob."""
    if not tot_sec or tot_sec <= 0 or cur_sec is None or cur_sec <= 0:
        return 0, TRACK_X
    ratio = max(0.0, min(1.0, float(cur_sec) / float(tot_sec)))
    fill_w = int(round(TRACK_W * ratio))
    head_x = TRACK_X + fill_w - (HEAD_W // 2)
    head_x = max(TRACK_X, min(TRACK_X + TRACK_W - HEAD_W, head_x))
    return fill_w, head_x


def compute_title_badge_geometry(title_text, se_text=""):
    """Computes FHD geometry for the movie/series title and Sxx·Exx badge above the infobar."""
    title_str = str(title_text or "LukaConnect Video").strip()
    se_str = str(se_text or "").strip()
    if se_str:
        badge_w = 148
        gap = 16
        est_title_w = max(140, len(title_str) * 18 + 16)
        title_w = min(1360, est_title_w)
        badge_x = TITLE_X + title_w + gap
        return {
            "title_w": title_w,
            "has_badge": True,
            "badge_x": badge_x,
            "badge_w": badge_w,
        }
    return {
        "title_w": 1520,
        "has_badge": False,
        "badge_x": 0,
        "badge_w": 0,
    }


def _build_button_widgets_xml(card_bg):
    parts = []
    for name in BUTTON_ORDER:
        b = BUTTON_DEFS[name]
        x = b["x"]
        w = b["w"]
        icon = b["icon"]
        icon_x = x + 14
        icon_y = BUTTON_Y + (BUTTON_H - 36) // 2
        txt_x = x + 56
        txt_w = w - 68
        parts.append(
            f'        <widget name="btnbox_{name}" position="{x},{BUTTON_Y}" size="{w},{BUTTON_H}" '
            f'backgroundColor="{card_bg}" transparent="0" cornerRadius="28" zPosition="2" />\n'
            f'        <widget name="btnicon_{name}" position="{icon_x},{icon_y}" size="36,36" '
            f'pixmap="{{skin_dir}}/modern_player/{icon}" alphatest="blend" transparent="1" scale="1" zPosition="3" />\n'
            f'        <widget name="btntxt_{name}" position="{txt_x},{BUTTON_Y}" size="{txt_w},{BUTTON_H}" '
            f'font="Regular;22" foregroundColor="#FFFFFF" transparent="1" halign="left" valign="center" '
            f'noWrap="1" zPosition="4" />'
        )
    return "\n".join(parts)


def build_modern_player_skin(colors=None):
    """Builds the Modern Player FHD XML skin using the active skin palette."""
    c = colors if isinstance(colors, dict) else get_modern_colors()
    panel_bg = c["panel_bg"]
    card_bg = c["card_bg"]
    header_bg = c["header_bg"]
    track_bg = c["track_bg"]
    ring_h = RING_Y1 - RING_Y0
    ring_bottom_y = RING_Y1 - RING_T
    ring_right_x = RING_X + RING_W - RING_T

    return (
        """
    <screen name="LukaConnectModernPlayer" position="0,0" size="1920,1080" zPosition="0" backgroundColor="#ff000000" flags="wfNoBorder">
        <!-- Bottom Skin-Matched Infobar Card (top screen stays clear for Top-Left / Top-Right Logos) -->
        <widget name="dimbottom" position="24,734" size="1872,322" backgroundColor="{panel_bg}" transparent="0" cornerRadius="24" zPosition="0" />
        <widget name="bar_accent" position="48,734" size="1824,4" backgroundColor="{theme_hex}" transparent="0" cornerRadius="2" zPosition="1" />

        <!-- Row 1: Movie / Episode Title + Badge + Clock just above Progress Bar -->
        <widget name="title" position="52,750" size="1360,52" font="Regular;34" foregroundColor="#FFFFFF" transparent="1" halign="left" valign="center" noWrap="1" zPosition="3" />
        <widget name="se_badge" position="1428,755" size="148,42" font="Regular;22" foregroundColor="{theme_hex}" backgroundColor="{header_bg}" transparent="0" halign="center" valign="center" cornerRadius="10" zPosition="3" />
        <widget name="time" position="1620,754" size="248,44" font="Regular;26" foregroundColor="#FFD700" transparent="1" halign="right" valign="center" noWrap="1" zPosition="3" />

        <!-- Top-Center Seek / Action Toast (clear of both Top-Left & Top-Right Logos) -->
        <widget name="toast" position="610,56" size="700,66" font="Regular;26" foregroundColor="#FFFFFF" backgroundColor="{header_bg}" transparent="0" halign="center" valign="center" cornerRadius="28" noWrap="1" zPosition="10" />

        <!-- Center Play/Pause Focusable Circle -->
        <widget name="paused" position="900,480" size="120,120" font="Regular;52" foregroundColor="#FFFFFF" backgroundColor="{header_bg}" transparent="0" halign="center" valign="center" cornerRadius="60" zPosition="4" />

        <!-- Row 2: Stream Metadata Badges + Status -->
        <widget name="badge_quality" position="52,812" size="95,30" font="Regular;18" foregroundColor="{theme_hex}" backgroundColor="{card_bg}" transparent="0" halign="center" valign="center" cornerRadius="8" zPosition="3" />
        <widget name="badge_res" position="157,812" size="135,30" font="Regular;18" foregroundColor="#FFFFFF" backgroundColor="{card_bg}" transparent="0" halign="center" valign="center" cornerRadius="8" zPosition="3" />
        <widget name="badge_fps" position="302,812" size="90,30" font="Regular;18" foregroundColor="#76FF03" backgroundColor="{card_bg}" transparent="0" halign="center" valign="center" cornerRadius="8" zPosition="3" />
        <widget name="badge_vcodec" position="402,812" size="115,30" font="Regular;18" foregroundColor="#D0D8E5" backgroundColor="{card_bg}" transparent="0" halign="center" valign="center" cornerRadius="8" zPosition="3" />
        <widget name="badge_acodec" position="527,812" size="110,30" font="Regular;18" foregroundColor="#D0D8E5" backgroundColor="{card_bg}" transparent="0" halign="center" valign="center" cornerRadius="8" zPosition="3" />
        <widget name="status" position="655,812" size="1213,30" font="Regular;20" foregroundColor="#B0B8C8" transparent="1" halign="right" valign="center" noWrap="1" zPosition="3" />

        <!-- Row 3: Timeline Focus Ring + Elapsed, Track, Fill, Shorter Knob, Total -->
        <widget name="ringtop" position="{ring_x},{ring_y0}" size="{ring_w},{ring_t}" backgroundColor="{theme_hex}" transparent="0" zPosition="4" />
        <widget name="ringbottom" position="{ring_x},{ring_bottom_y}" size="{ring_w},{ring_t}" backgroundColor="{theme_hex}" transparent="0" zPosition="4" />
        <widget name="ringleft" position="{ring_x},{ring_y0}" size="{ring_t},{ring_h}" backgroundColor="{theme_hex}" transparent="0" zPosition="4" />
        <widget name="ringright" position="{ring_right_x},{ring_y0}" size="{ring_t},{ring_h}" backgroundColor="{theme_hex}" transparent="0" zPosition="4" />

        <widget name="elapsed" position="54,873" size="134,48" font="Regular;26" foregroundColor="#FFFFFF" transparent="1" halign="left" valign="center" noWrap="1" zPosition="3" />
        <widget name="track" position="{track_x},{track_y}" size="{track_w},{track_h}" backgroundColor="{track_bg}" transparent="0" cornerRadius="4" zPosition="1" />
        <widget name="fill" position="{track_x},{track_y}" size="2,{track_h}" backgroundColor="{theme_hex}" transparent="0" cornerRadius="4" zPosition="3" />
        <widget name="head" position="{track_x},{head_y}" size="{head_w},{head_h}" backgroundColor="{theme_hex}" transparent="0" cornerRadius="5" zPosition="4" />
        <widget name="total" position="1732,873" size="134,48" font="Regular;26" foregroundColor="#CCCCCC" transparent="1" halign="right" valign="center" noWrap="1" zPosition="3" />

        <!-- Row 4: Bottom Navigable Option Pill Row -->
        <widget name="btnframe" position="364,951" size="226,74" backgroundColor="{theme_hex}" transparent="0" cornerRadius="31" zPosition="1" />
"""
        .replace("{panel_bg}", panel_bg)
        .replace("{card_bg}", card_bg)
        .replace("{header_bg}", header_bg)
        .replace("{track_bg}", track_bg)
        .replace("{ring_x}", str(RING_X))
        .replace("{ring_w}", str(RING_W))
        .replace("{ring_y0}", str(RING_Y0))
        .replace("{ring_bottom_y}", str(ring_bottom_y))
        .replace("{ring_right_x}", str(ring_right_x))
        .replace("{ring_t}", str(RING_T))
        .replace("{ring_h}", str(ring_h))
        .replace("{track_x}", str(TRACK_X))
        .replace("{track_w}", str(TRACK_W))
        .replace("{track_y}", str(TRACK_Y))
        .replace("{track_h}", str(TRACK_H))
        .replace("{head_x}", str(TRACK_X))
        .replace("{head_y}", str(HEAD_Y))
        .replace("{head_w}", str(HEAD_W))
        .replace("{head_h}", str(HEAD_H))
        + _build_button_widgets_xml(card_bg)
        + "\n    </screen>\n"
    )


MODERN_PLAYER_SKIN = build_modern_player_skin()


def _parse_title_and_episode(stream_data):
    raw_title = (stream_data.get("title") or "LukaConnect Video").strip()
    season = stream_data.get("season")
    episode = stream_data.get("episode")
    if season is not None and episode is not None:
        try:
            s_num = int(season)
            e_num = int(episode)
            se_text = f"S{s_num:02d} · E{e_num:02d}"
            clean_title = re.sub(rf"\s+S0*{s_num}E0*{e_num}\b", "", raw_title, flags=re.IGNORECASE).strip()
            return (clean_title or raw_title), se_text
        except Exception:
            pass
    return raw_title, ""


def _make_grgb(hex_color):
    if gRGB is not None:
        try:
            return gRGB(int(str(hex_color).lstrip("#"), 16))
        except Exception:
            pass
    if parseColor is not None:
        try:
            return parseColor(hex_color)
        except Exception:
            pass
    return None


class LukaConnectModernPlayer(Screen):
    """
    Interactive fullscreen Modern Player matching active skin palette across 3 focus areas:
      1) Center Play / Pause circle
      2) Timeline scrubber with debounced LEFT/RIGHT seeking & focus ring
      3) Bottom pill buttons: Back, Subtitles, Audio, Quality, SubsPro, Sub Style, Quick Seek
    """
    skin = MODERN_PLAYER_SKIN

    def __init__(self, session, stream_data, initial_variant=None):
        Screen.__init__(self, session)
        self.helpList = []
        self.session = session
        self._colors = get_modern_colors()
        self.skin = get_adapted_skin(build_modern_player_skin(self._colors))

        self.stream_data = stream_data or {}
        self.variants = self.stream_data.get("variants", [])
        self.subtitles = self.stream_data.get("subtitles", [])
        self.current_variant = initial_variant or (self.variants[0] if self.variants else None)
        self.current_url = (
            self.current_variant.get("play_url") or self.current_variant.get("url")
            if isinstance(self.current_variant, dict)
            else self.stream_data.get("master_url")
        )
        self.active_sub_url = None
        self.active_sub_path = None
        self.hls_proxy = None
        self.last_service = self.session.nav.getCurrentlyPlayingServiceReference()
        self.is_stopping = False
        self._switching_server = False
        self._audio_auto_selected = False
        self.is_paused = False
        self.bar_on = True
        self.last_pts = 0
        self.duration_sec = 0

        self._seek_streak = 0
        self._pending_seek_sec = None
        self._last_fill_w = 0
        self._toast_visible = False

        self.nav = ModernPlayerNav(BUTTON_ORDER)
        self._title_text, self._se_text = _parse_title_and_episode(self.stream_data)
        self._title_geom = compute_title_badge_geometry(self._title_text, self._se_text)
        self._has_se_badge = bool(self._title_geom["has_badge"])

        # Infobar Container, Title, Episode Badge & Clock
        self["dimbottom"] = Label("")
        self["bar_accent"] = Label("")
        self["title"] = Label(self._title_text)
        self["se_badge"] = Label(self._se_text)
        self["time"] = Label(time.strftime("%H:%M:%S"))

        # Toast & Centre Play/Pause
        self["toast"] = Label("")
        self["paused"] = Label("II")

        # Stream Metadata & Status
        self["badge_quality"] = Label("Auto")
        self["badge_res"] = Label("...")
        self["badge_fps"] = Label("")
        self["badge_vcodec"] = Label("")
        self["badge_acodec"] = Label("")
        self["status"] = Label("Buffering...")

        # Timeline Ring, Track, Fill, Head, Clocks
        self["ringtop"] = Label("")
        self["ringbottom"] = Label("")
        self["ringleft"] = Label("")
        self["ringright"] = Label("")
        self["elapsed"] = Label("00:00:00")
        self["track"] = Label("")
        self["fill"] = Label("")
        self["head"] = Label("")
        self["total"] = Label("00:00:00")

        # Bottom Focusable Button Row
        self["btnframe"] = Label("")
        for name in BUTTON_ORDER:
            self[f"btnbox_{name}"] = Label("")
            self[f"btnicon_{name}"] = Pixmap()
            self[f"btntxt_{name}"] = Label(BUTTON_DEFS[name]["label"])

        self._bar_widgets = [
            "dimbottom", "bar_accent",
            "title", "time",
            "badge_quality", "badge_res", "badge_fps", "badge_vcodec", "badge_acodec",
            "status",
            "elapsed", "track", "head", "total",
        ]
        for name in BUTTON_ORDER:
            self._bar_widgets.extend([f"btnbox_{name}", f"btnicon_{name}", f"btntxt_{name}"])

        # Instantiate Subtitle & Logo Overlays from .player
        from .player import LukaConnectLogoOverlay, LukaConnectSubtitleOverlay
        self.sub_overlay = self.session.instantiateDialog(LukaConnectSubtitleOverlay)
        self.sub_overlay.hide()

        self.show_logo_enabled = get_show_logo()
        self.logo_overlay = None
        if self.show_logo_enabled:
            self.logo_overlay = self.session.instantiateDialog(
                LukaConnectLogoOverlay, position=get_logo_position()
            )
            self.logo_overlay.hide()

        # Timers
        self.poll_timer = eTimer()
        self.poll_timer.callback.append(self.update_playback_info)

        self.hide_timer = eTimer()
        self.hide_timer.callback.append(self._on_hide_timer)

        self.toast_timer = eTimer()
        self.toast_timer.callback.append(self._hide_toast)

        self.seek_commit_timer = eTimer()
        self.seek_commit_timer.callback.append(self._commit_pending_seek)

        # Strictly non-overlapping ActionMaps: NEVER put InfobarSeekActions in the same
        # ActionMap as DirectionActions, because both map KEY_LEFT/KEY_RIGHT -> left/right
        # and would fire 2 navigation steps per press!
        self["actions"] = ActionMap([
            "OkCancelActions",
            "DirectionActions",
            "ColorActions",
            "NumberActions",
            "MenuActions",
        ], {
            "up": lambda: self._nav_key("up"),
            "down": lambda: self._nav_key("down"),
            "left": lambda: self._nav_key("left"),
            "right": lambda: self._nav_key("right"),
            "ok": lambda: self._nav_key("ok"),
            "cancel": self._on_cancel_key,
            "red": self.exit_player,
            "green": self.open_quality_selector,
            "yellow": self.open_subtitle_selector,
            "blue": self.audioSelection,
            "menu": self.open_instant_sub_style,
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

        self["seek_actions"] = ActionMap(["InfobarSeekActions"], {
            "playpauseService": self.toggle_play_pause,
            "pauseService": self.pause_playback,
            "unPauseService": self.resume_playback,
            "seekFwd": lambda: self._quick_delta_seek(15),
            "seekBack": lambda: self._quick_delta_seek(-15),
        }, -1)

        self["stop_actions"] = ActionMap(["MediaPlayerActions"], {
            "stop": self.exit_player,
        }, -1)

        self["subtitle_actions"] = ActionMap(["InfobarSubtitleActions"], {
            "subtitleSelection": self.open_subssupportpro_downloader,
            "subtitles": self.open_subssupportpro_downloader,
        }, -1)

        self["audio_actions"] = ActionMap(["InfobarAudioSelectionActions"], {
            "audioSelection": self.audioSelection,
        }, -1)

        self["epg_actions"] = ActionMap(["EPGSelectActions"], {
            "info": self.open_episode_selector,
        }, -1)

        self["ch_actions"] = ActionMap(["ChannelSelectBaseActions"], {
            "nextBouquet": self.open_episode_selector,
            "prevBouquet": self.open_episode_selector,
        }, -1)

        self.__event_tracker = ServiceEventTracker(screen=self, eventmap={
            iPlayableService.evStart: self._on_service_start,
        })

        self.onLayoutFinish.append(self._on_layout_ready)
        self.onFirstExecBegin.append(self.start_playback)
        self.onClose.append(self.cleanup)

    def _on_layout_ready(self):
        geom = self._title_geom
        if getattr(self["title"], "instance", None):
            self["title"].instance.resize(scale_size(geom["title_w"], TITLE_H))
        if self._has_se_badge and getattr(self["se_badge"], "instance", None):
            self["se_badge"].instance.move(scale_point(geom["badge_x"], 755))
            self["se_badge"].instance.resize(scale_size(geom["badge_w"], 42))
        else:
            self["se_badge"].hide()

        self["toast"].hide()
        self["fill"].hide()
        self._show_bar(6000)

    def _try_auto_select_audio(self, service=None):
        if self._audio_auto_selected:
            return
        svc = service or self.session.nav.getCurrentService()
        pref_audio = self.stream_data.get("audio_lang") or get_audio_lang()
        from .player import auto_select_preferred_audio
        if auto_select_preferred_audio(svc, pref_audio):
            self._audio_auto_selected = True

    def _on_service_start(self):
        if not self.is_stopping:
            self._show_bar(6000)
            self._try_auto_select_audio()

    def _on_hide_timer(self):
        if not self.is_paused:
            self._hide_bar()

    def _sync_screen_visibility(self):
        """Hides the fullscreen eWindow when idle so Volume bar & SubtitleOverlay are never occluded."""
        if self.bar_on or self.is_paused or self._toast_visible:
            self.show()
        else:
            self.hide()

    def _show_toast(self, text, timeout_ms=1600):
        self.toast_timer.stop()
        self._toast_visible = True
        self["toast"].setText(str(text))
        self["toast"].show()
        self._sync_screen_visibility()
        self.toast_timer.start(timeout_ms, True)

    def _hide_toast(self):
        self.toast_timer.stop()
        self._toast_visible = False
        self["toast"].hide()
        self._sync_screen_visibility()

    def _set_center_bg(self, hex_color):
        inst = getattr(self["paused"], "instance", None)
        if not inst:
            return
        col = _make_grgb(hex_color)
        if col is not None:
            try:
                inst.setBackgroundColor(col)
                inst.invalidate()
            except Exception:
                pass

    def _paint_focus(self):
        area = self.nav.area
        visible = self.bar_on

        if visible and area == "centre":
            self._set_center_bg(self._colors["accent"])
        else:
            self._set_center_bg(self._colors["header_bg"])

        ring_widgets = ("ringtop", "ringbottom", "ringleft", "ringright")
        if visible and area == "timeline":
            for rw in ring_widgets:
                self[rw].show()
        else:
            for rw in ring_widgets:
                self[rw].hide()

        focused_btn = None
        frame = self["btnframe"]
        frame_inst = getattr(frame, "instance", None)
        if visible and area == "buttons" and self.nav.names:
            focused_btn = self.nav.current_button
            bdef = BUTTON_DEFS.get(focused_btn)
            if bdef and frame_inst:
                frame.hide()
                frame_inst.move(scale_point(bdef["x"] - 3, BUTTON_Y - 3))
                frame_inst.resize(scale_size(bdef["w"] + 6, BUTTON_H + 6))
                frame.show()
                try:
                    frame_inst.invalidate()
                except Exception:
                    pass
            else:
                frame.hide()
        else:
            frame.hide()

        accent_col = _make_grgb(self._colors["accent"])
        white_col = _make_grgb("#FFFFFF")
        for name in self.nav.names:
            lbl_inst = getattr(self[f"btntxt_{name}"], "instance", None)
            if lbl_inst:
                target_col = accent_col if (visible and area == "buttons" and name == focused_btn) else white_col
                if target_col is not None:
                    try:
                        lbl_inst.setForegroundColor(target_col)
                        lbl_inst.invalidate()
                    except Exception:
                        pass

    def _show_bar(self, timeout=6000):
        self.hide_timer.stop()
        if getattr(self, "sub_overlay", None):
            self.sub_overlay.set_suppressed(True)
        self.bar_on = True
        self._sync_screen_visibility()
        for wname in self._bar_widgets:
            self[wname].show()
        if self._has_se_badge:
            self["se_badge"].show()
        else:
            self["se_badge"].hide()
        if self._last_fill_w > 0:
            self["fill"].show()
        else:
            self["fill"].hide()
        self["paused"].show()

        if getattr(self, "logo_overlay", None) and self.logo_overlay.has_logo:
            self.logo_overlay.show()

        self._paint_focus()
        if timeout > 0 and not self.is_paused:
            self.hide_timer.start(timeout, True)

    def _hide_bar(self):
        self.hide_timer.stop()
        self.bar_on = False
        for wname in self._bar_widgets:
            self[wname].hide()
        self["se_badge"].hide()
        self["fill"].hide()
        self["btnframe"].hide()
        for rw in ("ringtop", "ringbottom", "ringleft", "ringright"):
            self[rw].hide()

        if getattr(self, "logo_overlay", None):
            self.logo_overlay.hide()

        if self.is_paused:
            self._set_center_bg(self._colors["header_bg"])
            self["paused"].setText("▶")
            self["paused"].show()
        else:
            self["paused"].hide()

        self._sync_screen_visibility()

        if getattr(self, "sub_overlay", None) and self.active_sub_url:
            self.sub_overlay.set_suppressed(False)

    def _bump_hide_timer(self):
        if self.bar_on:
            self.hide_timer.stop()
            if not self.is_paused:
                self.hide_timer.start(6000, True)

    def _nav_key(self, key):
        if not self.bar_on:
            self.nav.reset_to_timeline()
            self._show_bar(6000)
            if key in ("left", "right"):
                self._step_seek(-1 if key == "left" else 1)
            return

        if key in ("up", "down") or self.nav.area != "timeline" or key == "ok":
            self._seek_streak = 0
        self._bump_hide_timer()

        action = self.nav.key(key)
        if action is None:
            self._paint_focus()
            return

        if action == "toggle":
            self.toggle_play_pause()
        elif action == "timeline_back":
            self._step_seek(-1)
        elif action == "timeline_fwd":
            self._step_seek(1)
        elif action == "seek_back":
            self.open_quick_seek_left()
        elif action == "seek_fwd":
            self.open_quick_seek_right()
        elif action == "subtitles":
            self.open_subtitle_selector()
        elif action == "audio":
            self.audioSelection()
        elif action == "quality":
            self.open_quality_selector()
        elif action == "subspro":
            self.open_subssupportpro_downloader()
        elif action == "substyle":
            self.open_instant_sub_style()

    def _on_cancel_key(self):
        if back_action(self.bar_on) == "hide":
            self._hide_bar()
        else:
            self.exit_player()

    def _apply_progress_ui(self, cur_sec, tot_sec):
        fill_w, head_x = compute_progress_geometry(cur_sec, tot_sec)
        self._last_fill_w = fill_w
        if fill_w > 0 and getattr(self["fill"], "instance", None):
            self["fill"].instance.resize(scale_size(fill_w, TRACK_H))
            if self.bar_on:
                self["fill"].show()
        else:
            self["fill"].hide()
        if getattr(self["head"], "instance", None):
            self["head"].instance.move(scale_point(head_x, HEAD_Y))

    def _step_seek(self, direction):
        self._seek_streak += 1
        if self._seek_streak <= 3:
            step = 10
        elif self._seek_streak <= 7:
            step = 30
        else:
            step = 60

        base = self._pending_seek_sec if self._pending_seek_sec is not None else self.last_pts
        target = max(0, base + direction * step)
        if self.duration_sec > 0:
            target = min(target, self.duration_sec)
        self._pending_seek_sec = target

        self["elapsed"].setText(time.strftime("%H:%M:%S", time.gmtime(target)))
        self._apply_progress_ui(target, self.duration_sec)

        sign = "+" if direction > 0 else "−"
        self._show_toast(f"{sign}{step} s  →  {time.strftime('%H:%M:%S', time.gmtime(target))}")
        self.seek_commit_timer.start(450, True)

    def _commit_pending_seek(self):
        self.seek_commit_timer.stop()
        target = self._pending_seek_sec
        self._pending_seek_sec = None
        self._seek_streak = 0
        if target is None or self.is_stopping:
            return
        self.do_seek(target)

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
        self.is_paused = False
        self["paused"].setText("II")

        from .player import extract_prefetched_playlists, load_stream_logo_async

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
            play_url = (
                f"{self.current_url}#User-Agent={urllib.parse.quote(ua)}"
                f"&Referer={urllib.parse.quote(ref)}&Origin={urllib.parse.quote(orig)}"
            )

        log_info("ModernPlayer starting playback: %s (url: %s)", self.stream_data.get("title", "LukaConnect"), play_url)

        sref = eServiceReference(4097, 0, play_url)
        sref.setName(self.stream_data.get("title", "LukaConnect"))
        self.session.nav.playService(sref)

        if isinstance(self.current_variant, dict):
            lbl = self.current_variant.get("resolution") or self.current_variant.get("label", "Stream")
            self["badge_quality"].setText(lbl.split()[0])
        else:
            self["badge_quality"].setText("Auto")

        if self.show_logo_enabled and self.logo_overlay:
            load_stream_logo_async(
                self.stream_data,
                self._on_logo_downloaded,
                is_stopping_fn=lambda: self.is_stopping,
            )

        self.poll_timer.start(1000)
        self._show_bar(6000)

        if resume_pts > 0:
            def _seek_resume():
                self.do_seek(resume_pts)
            eTimer.singleShot(1500, _seek_resume)

    def _on_logo_downloaded(self, local_path):
        if not self.is_stopping and local_path and os.path.exists(local_path) and self.logo_overlay:
            self.logo_overlay.load_logo_file(local_path)
            if self.bar_on:
                self.logo_overlay.show()

    def update_playback_info(self):
        self["time"].setText(time.strftime("%H:%M:%S"))
        service = self.session.nav.getCurrentService()
        if not service:
            return

        seek = service.seek()
        if seek and self._pending_seek_sec is None:
            pos = seek.getPlayPosition()
            dur = seek.getLength()
            if pos and dur and len(pos) == 2 and len(dur) == 2 and not pos[0] and not dur[0] and dur[1] > 0:
                cur_sec = max(0, int(pos[1]) // 90000)
                tot_sec = max(0, int(dur[1]) // 90000)
                self.last_pts = cur_sec
                self.duration_sec = tot_sec

                self["elapsed"].setText(time.strftime("%H:%M:%S", time.gmtime(cur_sec)))
                self["total"].setText(time.strftime("%H:%M:%S", time.gmtime(tot_sec)))
                self._apply_progress_ui(cur_sec, tot_sec)

                if cur_sec > 0 and not self.is_paused and self["status"].getText() == "Buffering...":
                    if self.stream_data.get("media_type") == "tv":
                        self["status"].setText("UP/DOWN: Area  |  INFO: Episodes (Backdrops)  |  EXIT: Hide")
                    else:
                        self["status"].setText("UP/DOWN: Select Area  |  LEFT/RIGHT: Scrub / Choose  |  EXIT: Hide")

                if self.sub_overlay:
                    self.sub_overlay.update_pts(cur_sec * 1000)

        info = service.info()
        if info:
            from .player import CODEC_DATA
            w = info.getInfo(iServiceInformation.sVideoWidth)
            h = info.getInfo(iServiceInformation.sVideoHeight)
            if w > 0 and h > 0:
                prog = "p" if info.getInfo(iServiceInformation.sProgressive) == 1 else "i"
                self["badge_res"].setText(f"{w}x{h}{prog}")

            fps_raw = info.getInfo(iServiceInformation.sFrameRate)
            if fps_raw > 0:
                self["badge_fps"].setText(f"{round(fps_raw / 1000, 2)} fps")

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
        self["paused"].setText("▶")
        self["status"].setText("Paused — Press OK to Resume")
        self._show_bar(0)

    def resume_playback(self):
        service = self.session.nav.getCurrentService()
        pauseable = service and service.pause()
        if not pauseable:
            return
        if self.is_paused:
            pauseable.unpause()
            self.is_paused = False
            self["paused"].setText("II")
            self["status"].setText("Playing")
            self._hide_bar()

    def _quick_delta_seek(self, delta_sec):
        self.seek_commit_timer.stop()
        self._pending_seek_sec = None
        self._seek_streak = 0
        target = max(0, self.last_pts + delta_sec)
        sign = "+" if delta_sec > 0 else "−"
        self._show_toast(f"{sign}{abs(delta_sec)} s")
        self.do_seek(target)

    def open_quick_seek_left(self):
        from .player import LukaConnectQuickSeekDialog
        self.session.openWithCallback(
            self.on_seek_dialog_closed, LukaConnectQuickSeekDialog, initial_direction=-1)

    def open_quick_seek_right(self):
        from .player import LukaConnectQuickSeekDialog
        self.session.openWithCallback(
            self.on_seek_dialog_closed, LukaConnectQuickSeekDialog, initial_direction=1)

    def on_seek_dialog_closed(self, result):
        if not result:
            return
        direction, minutes = result
        if minutes > 0:
            self.jump_time(direction * minutes)

    def seek_to_start(self):
        self.seek_commit_timer.stop()
        self._pending_seek_sec = None
        self._seek_streak = 0
        self._show_bar(6000)
        service = self.session.nav.getCurrentService()
        seek = service and service.seek()
        if seek:
            seek.seekTo(0)
            self.last_pts = 0
            self._show_toast("Start  →  00:00:00")
            self.update_playback_info()

    def jump_time(self, minutes):
        self.seek_commit_timer.stop()
        self._pending_seek_sec = None
        self._seek_streak = 0
        self._show_bar(6000)
        pts_jump = minutes * 60 * 90000
        service = self.session.nav.getCurrentService()
        seek = service and service.seek()
        if seek:
            length = seek.getLength()
            position = seek.getPlayPosition()
            if position and length and not position[0] and not length[0] and length[1] > 0:
                target = max(0, min(position[1] + pts_jump, length[1]))
                seek.seekTo(target)
                sign = "+" if minutes > 0 else "−"
                self._show_toast(f"{sign}{abs(minutes)} min")
                self.update_playback_info()

    def do_seek(self, sec):
        service = self.session.nav.getCurrentService()
        seek = service and service.seek()
        if seek:
            length = seek.getLength()
            target_pts = max(0, int(sec) * 90000)
            if length and not length[0] and length[1] > 0:
                target_pts = min(target_pts, length[1])
            seek.seekTo(target_pts)
            self.last_pts = max(0, int(sec))
            self._bump_hide_timer()
            self.update_playback_info()

    def open_quality_selector(self):
        from .player import LukaConnectQualityDialog
        self.session.openWithCallback(
            self._on_quality_selected,
            LukaConnectQualityDialog,
            self.variants,
            self.current_url,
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
        if self.stream_data.get("media_type") != "tv" or not self.stream_data.get("media_id"):
            return
        from .player import LukaConnectEpisodeDialog
        self.session.openWithCallback(
            self._on_episode_selected,
            LukaConnectEpisodeDialog,
            self.stream_data["media_id"],
            current_season=self.stream_data.get("season") or 1,
            current_episode=self.stream_data.get("episode") or 1,
            show_title=self._title_text or self.stream_data.get("title", ""),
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
        self._show_toast(f"Loading {se_msg}...", timeout_ms=4000)
        self["status"].setText(f"Loading {se_msg}...")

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
                    self._show_toast("Episode load failed")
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
                base_t = self._title_text or "TV Show"
                new_data["title"] = f"{base_t} {se_msg}"
                if isinstance(ep_dict, dict) and ep_dict.get("still_url"):
                    new_data["backdrop"] = ep_dict["still_url"]
                new_data["season"] = target_season
                new_data["episode"] = target_episode

                self.stream_data = new_data
                self._title_text, self._se_text = _parse_title_and_episode(self.stream_data)
                self._title_geom = compute_title_badge_geometry(self._title_text, self._se_text)
                self["title"].setText(self._title_text)
                if self._se_text:
                    self["se_badge"].setText(self._se_text)
                    self["se_badge"].show()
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
                self._show_toast(f"Playing {se_msg}")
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
        from .player import LukaConnectSubtitleDialog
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
        """Launch SubsSupportPro to search and download an external subtitle."""
        from .player import SUBSSUPPORTPRO_INSTALLED
        if not SUBSSUPPORTPRO_INSTALLED:
            self.session.open(
                MessageBox,
                "SubsSupportPro plugin is not installed.",
                MessageBox.TYPE_WARNING,
                timeout=5,
            )
            return

        from .player import E2SubsSeeker, SubsProSearch, initSubsProSettings
        search_title = self._title_text or (self.stream_data.get("title") or "").strip()
        titles_to_search = [search_title] if search_title else []

        def _on_subs_downloaded(srt_path=None):
            if srt_path and os.path.exists(srt_path):
                log_info("[SUBS] Selected SubsSupportPro subtitle: %s", srt_path)
                self.active_sub_url = srt_path
                self.active_sub_path = srt_path
                if self.sub_overlay:
                    self.sub_overlay.set_srt_file(srt_path)
                    if self.bar_on and not self.is_paused:
                        self._hide_bar()
                    else:
                        self.sub_overlay.set_suppressed(self.bar_on)
                self._show_toast(f"Subtitle: {os.path.basename(srt_path)}")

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
            self.session.open(
                MessageBox,
                f"Failed to open SubsSupportPro:\n{e}",
                MessageBox.TYPE_ERROR,
                timeout=5,
            )

    def open_instant_sub_style(self):
        """Open live instant subtitle customization dialog."""
        from .player import LukaConnectInstantSubStyleDialog
        if self.bar_on:
            self._hide_bar()
        self.session.open(LukaConnectInstantSubStyleDialog, sub_overlay=self.sub_overlay)

    def _on_subtitle_selected(self, sub_item):
        if sub_item == "SUB_STYLE":
            self.open_instant_sub_style()
            return

        if sub_item == "SUBSSUPPORTPRO":
            self.open_subssupportpro_downloader()
            return

        if sub_item == "OFF":
            log_info("[SUBS] User disabled subtitles")
            self.active_sub_url = None
            if self.sub_overlay:
                self.sub_overlay.set_srt_file(None)
                self.sub_overlay.set_suppressed(False)
                self.sub_overlay.hide()
            self._show_toast("Subtitles Off")
            return

        if sub_item and isinstance(sub_item, dict):
            url = sub_item.get("url")
            sub_lang = sub_item.get("language", "")
            sub_name = sub_item.get("name", "Subtitle")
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
                    if self.sub_overlay:
                        self.sub_overlay.set_srt_file(local_path, lang_code=sub_lang)
                        if self.bar_on and not self.is_paused:
                            self._hide_bar()
                        else:
                            self.sub_overlay.set_suppressed(self.bar_on)
                    self._show_toast(f"Subtitle: {sub_name}")
                except Exception as e:
                    log_warn("[SUBS] Download sub error for %s: %s", url, e)

    def exit_player(self):
        if self.is_stopping:
            return
        self.is_stopping = True
        self.seek_commit_timer.stop()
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
        self.toast_timer.stop()
        self.seek_commit_timer.stop()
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
