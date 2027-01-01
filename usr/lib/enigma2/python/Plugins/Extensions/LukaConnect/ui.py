# -*- coding: utf-8 -*-
"""
ui.py - Main User Interface screens for LukaConnect plugin.
Provides TMDb/IMDb search, All EPG List grabber, item details,
season/episode picker, and settings with modern LukaTV skin styling.
All screens use explicit zPosition hierarchy, 3D action buttons, ePicLoad
for seamless JPEG/PNG rendering, asynchronous thread workers to prevent
main thread freezes, and dynamic gradient selection pixmaps with rounded corners.
"""

import os
import threading
import time
from Components.ActionMap import ActionMap
from Components.config import config
from Components.Label import Label
from Components.MenuList import MenuList
from Components.Pixmap import Pixmap
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Screens.VirtualKeyBoard import VirtualKeyBoard
from enigma import (  # type: ignore
    eListboxPythonMultiContent,
    ePicLoad,
    eTimer,
    gFont,
    RT_HALIGN_LEFT,
    RT_HALIGN_RIGHT,
    RT_VALIGN_CENTER,
)
from .favourites import (
    is_favourite,
    load_favourites,
    remove_favourite,
    toggle_favourite,
)
from .image_cache import download_image_async
from .logger import log_info, log_exception
from .modern_player import LukaConnectModernPlayer
from .player import LukaConnectPlayer
from .res_utils import (
    AUDIO_LANG_CHOICES,
    BG_COLORS,
    BG_COLOR_CHOICES,
    INFOBAR_STYLE_CHOICES,
    LOGO_POSITION_CHOICES,
    PLAYER_TYPE_CHOICES,
    PLUGIN_VERSION,
    STREAM_HOST_CHOICES,
    STREAM_SERVER_CHOICES,
    SUB_BG_TRANS_CHOICES,
    SUB_COLOR_CHOICES,
    SUB_LANG_CHOICES,
    SUB_OUTLINE_CHOICES,
    SUB_OUTLINE_COLOR_CHOICES,
    SUB_POS_CHOICES,
    SUB_SIZE_CHOICES,
    THEME_CHOICES,
    THEME_COLORS,
    get_adapted_skin,
    get_audio_lang,
    get_audio_lang_label,
    get_available_system_fonts,
    get_effective_stream_target,
    get_player_type,
    get_show_logo,
    get_stream_host,
    get_stream_server,
    get_stream_server_label,
    get_theme_hex,
    is_multi_host_server,
    scale_coord,
)
from .tmdb_imdb import (
    BEST_MOVIE_COLLECTIONS,
    SUPERSTARS_90S,
    clean_title_for_search,
    get_collection_movies,
    get_imdb_top_250,
    get_season_episodes_list,
    get_star_movies,
    get_tmdb_backdrop_url,
    get_tv_seasons_and_episodes,
    search_imdb,
    search_tmdb_multi,
    TMDB_API_KEY,
    _http_get_json
)
from .updater import OnlineUpdateMixin
from .vsembed_resolver import resolve_vsembed


def ensure_config():
    """Ensures config.plugins.LukaConnect subsection and entries are defined."""
    try:
        from Components.config import ConfigSelection, ConfigSubsection, ConfigYesNo, config
        if not hasattr(config.plugins, "LukaConnect"):
            config.plugins.LukaConnect = ConfigSubsection()
        if not hasattr(config.plugins.LukaConnect, "theme"):
            config.plugins.LukaConnect.theme = ConfigSelection(
                default="cyan",
                choices=THEME_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "bg_color"):
            config.plugins.LukaConnect.bg_color = ConfigSelection(
                default="midnight",
                choices=BG_COLOR_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "player_type"):
            config.plugins.LukaConnect.player_type = ConfigSelection(
                default="modern",
                choices=PLAYER_TYPE_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "infobar_style"):
            config.plugins.LukaConnect.infobar_style = ConfigSelection(
                default="modern",
                choices=INFOBAR_STYLE_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "show_logo"):
            config.plugins.LukaConnect.show_logo = ConfigYesNo(default=True)
        if not hasattr(config.plugins.LukaConnect, "logo_position"):
            config.plugins.LukaConnect.logo_position = ConfigSelection(
                default="top_right",
                choices=LOGO_POSITION_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "audio_lang"):
            config.plugins.LukaConnect.audio_lang = ConfigSelection(
                default="en",
                choices=AUDIO_LANG_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_lang"):
            config.plugins.LukaConnect.sub_lang = ConfigSelection(
                default="ar",
                choices=SUB_LANG_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_color"):
            config.plugins.LukaConnect.sub_color = ConfigSelection(
                default="#FFFF00",
                choices=SUB_COLOR_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_size"):
            config.plugins.LukaConnect.sub_size = ConfigSelection(
                default="42",
                choices=SUB_SIZE_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_pos"):
            config.plugins.LukaConnect.sub_pos = ConfigSelection(
                default="60",
                choices=SUB_POS_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_font"):
            config.plugins.LukaConnect.sub_font = ConfigSelection(
                default="Regular",
                choices=get_available_system_fonts()
            )
        if not hasattr(config.plugins.LukaConnect, "sub_bg"):
            config.plugins.LukaConnect.sub_bg = ConfigYesNo(default=False)
        if not hasattr(config.plugins.LukaConnect, "sub_bg_trans"):
            config.plugins.LukaConnect.sub_bg_trans = ConfigSelection(
                default="40",
                choices=SUB_BG_TRANS_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_outline"):
            config.plugins.LukaConnect.sub_outline = ConfigSelection(
                default="0",
                choices=SUB_OUTLINE_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "sub_outline_color"):
            config.plugins.LukaConnect.sub_outline_color = ConfigSelection(
                default="#000000",
                choices=SUB_OUTLINE_COLOR_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "stream_server"):
            config.plugins.LukaConnect.stream_server = ConfigSelection(
                default="auto",
                choices=STREAM_SERVER_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "stream_host"):
            config.plugins.LukaConnect.stream_host = ConfigSelection(
                default="auto",
                choices=STREAM_HOST_CHOICES
            )
        if not hasattr(config.plugins.LukaConnect, "preferred_quality"):
            config.plugins.LukaConnect.preferred_quality = ConfigSelection(
                default="auto",
                choices=[
                    ("auto", "Auto (Best)"),
                    ("1080p", "1080p FHD"),
                    ("720p", "720p HD"),
                    ("480p", "480p SD")
                ]
            )
        if not hasattr(config.plugins.LukaConnect, "resolution_mode"):
            config.plugins.LukaConnect.resolution_mode = ConfigSelection(
                default="auto",
                choices=[
                    ("auto", "Auto Detect"),
                    ("fhd", "Full HD (1920x1080)"),
                    ("wqhd", "WQHD (2560x1440)"),
                ]
            )
    except Exception:
        pass


ensure_config()


def get_active_player_class():
    """Returns LukaConnectModernPlayer or classic LukaConnectPlayer based on settings."""
    return LukaConnectModernPlayer if get_player_type() == "modern" else LukaConnectPlayer


def build_menu_entry(text, value, item_width=600, item_height=70):
    """Formats standard menu items using eListboxPythonMultiContent."""
    res = [value]
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(25), 0, scale_coord(item_width - 50), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        text,
        0xD4DCE6,
        0xFFFFFF
    ))
    return res


def build_search_result_entry(title, year, media_type, data, item_width=1000, item_height=75):
    """Formats search result items with title, year and media type tags."""
    res = [data]
    y_str = f" ({year})" if year else ""
    t_str = f"{title}{y_str}"
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(25), scale_coord(4), scale_coord(item_width - 160), scale_coord(item_height - 8),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        t_str,
        0xD4DCE6,
        0xFFFFFF
    ))
    tag = f"[{media_type.upper()}]"
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(item_width - 140), scale_coord(4), scale_coord(120), scale_coord(item_height - 8),
        1,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        tag,
        0xFFD700,
        0xFFF176
    ))
    return res


class LukaConnectMainScreen(Screen, OnlineUpdateMixin):
    """
    Main Navigation Hub for LukaConnect.
    """
    skin = """
    <screen name="LukaConnectMainScreen" position="0,0" size="1920,1080" backgroundColor="#10121A" flags="wfNoBorder">
        <!-- Background Wallpaper -->
        <eLabel position="0,0" size="1920,1080" backgroundColor="#10121A" zPosition="-3" />

        <!-- Top Header Card -->
        <eLabel position="40,30" size="1840,75" backgroundColor="#181D26" cornerRadius="16" zPosition="-1" />
        <widget name="header_title" position="70,48" size="560,40" font="Regular;32" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="update_status" position="650,48" size="720,40" font="Regular;24" foregroundColor="#00E5FF" halign="right" valign="center" transparent="1" zPosition="2" />
        <widget name="header_version" position="1400,48" size="180,40" font="Regular;26" foregroundColor="#888888" halign="right" transparent="1" zPosition="2" />
        <widget name="header_clock" position="1600,48" size="240,40" font="Regular;28" foregroundColor="#FFFFFF" halign="right" transparent="1" zPosition="2" />

        <!-- Left Menu Navigation Card -->
        <eLabel position="40,125" size="650,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="menu_list" position="65,155" size="600,770" selectionPixmap="{sel_600_70}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Right Preview & Info Card -->
        <eLabel position="720,125" size="1160,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="info_title" position="760,165" size="1080,45" font="Regular;32" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="preview_poster" position="760,230" size="270,400" alphatest="blend" scale="1" cornerRadius="16" zPosition="3" />
        <widget name="info_desc" position="1060,230" size="780,400" font="Regular;24" foregroundColor="#D0D8E5" transparent="1" zPosition="2" />

        <!-- Quick Tips Box -->
        <eLabel position="760,660" size="1080,240" backgroundColor="#181D26" cornerRadius="16" zPosition="1" />
        <widget name="tips_title" position="790,680" size="1020,35" font="Regular;26" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="tips_text" position="790,725" size="1020,150" font="Regular;22" foregroundColor="#CCCCCC" transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons (LukaTV style) -->
        <eLabel position="70,985" size="250,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="70,1031" size="250,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="70,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="350,985" size="250,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="350,1031" size="250,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="350,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="630,985" size="350,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="630,1031" size="350,6" backgroundColor="#FDD835" cornerRadius="3" zPosition="2" />
        <widget name="key_yellow" position="630,985" size="350,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="1010,985" size="250,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="1010,1031" size="250,6" backgroundColor="#1E88E5" cornerRadius="3" zPosition="2" />
        <widget name="key_blue" position="1010,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="1290,985" size="260,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="1290,1031" size="260,6" backgroundColor="{theme_hex}" cornerRadius="3" zPosition="2" />
        <widget name="key_info" position="1290,985" size="260,44" font="Regular;24" halign="center" valign="center" foregroundColor="{theme_hex}" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)

        self["header_title"] = Label("LukaConnect")
        self["header_version"] = Label(f"v{PLUGIN_VERSION}")
        self["header_clock"] = Label(time.strftime("%H:%M"))

        self.default_info_desc = (
            "Stream high-quality movies and TV series directly with LukaConnect.\n\n"
            "Features:\n"
            "• Search using TMDb ID or direct IMDb ID\n"
            "• Multi-quality streaming: 1080p FHD, 720p HD, 480p SD, or Auto\n"
            "• Embedded and online OpenSubtitles integration\n"
            "• All EPG List: Browse full channel schedule & stream online\n"
            "• Modern LukaTV-inspired sleek styling"
        )

        self["info_title"] = Label("Welcome to LukaConnect")
        self["info_desc"] = Label(self.default_info_desc)
        self["preview_poster"] = Pixmap()
        self["tips_title"] = Label("Quick Controls & Hotkeys")
        self["tips_text"] = Label(
            "Press [Yellow] at any time to open All EPG List and stream any TV program online!\n"
            "Use [OK] or [Green] to select an option, [Blue] for settings, and [Red] to exit."
        )

        self["key_red"] = Label("Exit")
        self["key_green"] = Label("Select / Open")
        self["key_yellow"] = Label("All EPG List")
        self["key_blue"] = Label("Settings")
        self["key_info"] = Label("INFO: About")

        # Multi-content Menu List for guaranteed visibility
        self["menu_list"] = MenuList(
            [], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["menu_list"].l.setFont(0, gFont("Regular", scale_coord(28)))
        self["menu_list"].l.setItemHeight(scale_coord(70))

        menu_items = [
            build_menu_entry("Search by TMDb (Movie / TV Series)",
                             "tmdb_search", item_width=580, item_height=70),
            build_menu_entry("Search by IMDb (Title or tt... ID)",
                             "imdb_search", item_width=580, item_height=70),
            build_menu_entry("All EPG List (Stream TV Programs)",
                             "epg_grabber", item_width=580, item_height=70),
            build_menu_entry("Popular Movies (Trending on TMDb)",
                             "tmdb_popular_movies", item_width=580, item_height=70),
            build_menu_entry("Popular TV Shows (Trending on TMDb)",
                             "tmdb_popular_tv", item_width=580, item_height=70),
            build_menu_entry("★ Favourites (Saved Movies & TV)",
                             "favourites", item_width=580, item_height=70),
            build_menu_entry("★ 90s Superstars Movie Collections",
                             "superstars_90s", item_width=580, item_height=70),
            build_menu_entry("★ Best Movie Collections (Franchises)",
                             "best_collections", item_width=580, item_height=70),
            build_menu_entry("★ IMDb Top 250 Movies",
                             "imdb_top_250", item_width=580, item_height=70),
            build_menu_entry("Download Manager",
                             "download_manager", item_width=580, item_height=70),
            build_menu_entry("Plugin Settings & Theme Colors",
                             "settings", item_width=580, item_height=70),
            build_menu_entry("Check for Online Updates",
                             "check_update", item_width=580, item_height=70)
        ]
        self["menu_list"].setList(menu_items)

        self.init_update_widget()
        self.onLayoutFinish.append(self.start_online_update_check)

        self.clock_timer = eTimer()
        self.clock_timer.callback.append(self.update_clock)
        self.clock_timer.start(10000, False)

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions", "EPGSelectActions"], {
            "ok": self.execute_menu_item,
            "green": self.execute_menu_item,
            "cancel": self.close,
            "red": self.close,
            "yellow": self.open_epg_grabber,
            "blue": self.open_settings,
            "info": self.open_about_info,
        }, -1)

    def open_about_info(self):
        self.session.open(LukaConnectAboutDialog)

    def update_clock(self):
        self["header_clock"].setText(time.strftime("%H:%M"))

    def execute_menu_item(self):
        sel = self["menu_list"].getCurrent()
        if not sel:
            return
        action = sel[0]
        if action == "tmdb_search":
            self.session.openWithCallback(
                self.on_search_input_tmdb, VirtualKeyBoard,
                title="Enter Movie/TV Title or TMDb ID (e.g. 6435):")
        elif action == "imdb_search":
            self.session.openWithCallback(
                self.on_search_input_imdb, VirtualKeyBoard,
                title="Enter Movie/TV Title or IMDb ID (e.g. tt0120791):")
        elif action == "epg_grabber":
            self.open_epg_grabber()
        elif action == "tmdb_popular_movies":
            self.open_trending("movie")
        elif action == "tmdb_popular_tv":
            self.open_trending("tv")
        elif action == "favourites":
            self.open_favourites()
        elif action == "superstars_90s":
            self.session.open(LukaConnectStarsScreen)
        elif action == "best_collections":
            self.session.open(LukaConnectCollectionsScreen)
        elif action == "imdb_top_250":
            self.open_imdb_top_250()
        elif action == "download_manager":
            from .download_manager import LukaConnectDownloadManagerScreen
            self.session.open(LukaConnectDownloadManagerScreen)
        elif action == "settings":
            self.open_settings()
        elif action == "check_update":
            self.start_online_update_check(force=True)

    def open_imdb_top_250(self):
        self["info_desc"].setText("Loading IMDb Top 250 Movies, please wait...")

        def _worker():
            results = get_imdb_top_250(limit=250)

            def _done():
                self["info_desc"].setText(self.default_info_desc)
                if results:
                    self.session.open(LukaConnectSearchScreen, results, "★ IMDb Top 250 Movies")
                else:
                    self.session.open(
                        MessageBox,
                        "Could not load IMDb Top 250 Movies.",
                        MessageBox.TYPE_WARNING,
                        timeout=4,
                    )

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

    def open_favourites(self):
        favs = load_favourites()
        if not favs:
            self.session.open(
                MessageBox,
                "Your Favourites list is empty.\n\nOpen any Movie or TV Show and press BLUE to add it to Favourites!",
                MessageBox.TYPE_INFO,
                timeout=5,
            )
            return
        self.session.open(LukaConnectSearchScreen, favs, "★ My Favourites", is_favourites=True)

    def on_search_input_tmdb(self, query):
        if not query or not query.strip():
            return
        q = query.strip()
        self["info_desc"].setText(f"Searching TMDb for '{q}', please wait...")

        def _worker():
            results = search_tmdb_multi(q)

            def _done():
                self["info_desc"].setText(self.default_info_desc)
                if results:
                    self.session.open(LukaConnectSearchScreen,
                                      results, f"TMDb Search: {q}")
                else:
                    self.session.open(
                        MessageBox, f"No results found on TMDb for:\n'{q}'", MessageBox.TYPE_INFO, timeout=4)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def on_search_input_imdb(self, query):
        if not query or not query.strip():
            return
        q = query.strip()
        self["info_desc"].setText(f"Searching IMDb for '{q}', please wait...")

        def _worker():
            results = search_imdb(q)

            def _done():
                self["info_desc"].setText(self.default_info_desc)
                if results:
                    self.session.open(LukaConnectSearchScreen,
                                      results, f"IMDb Search: {q}")
                else:
                    self.session.open(
                        MessageBox, f"No results found on IMDb for:\n'{q}'", MessageBox.TYPE_INFO, timeout=4)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def open_epg_grabber(self):
        self.session.open(LukaConnectEPGDialog)

    def open_trending(self, media_type):
        self["info_desc"].setText(
            f"Loading trending {media_type}s, please wait...")

        def _worker():
            url = f"https://api.themoviedb.org/3/trending/{media_type}/week?api_key={TMDB_API_KEY}"
            try:
                data = _http_get_json(url)
                results = []
                for r in data.get("results", [])[:25]:
                    title = r.get("title") or r.get("name") or "Unknown"
                    rel_date = r.get("release_date") or r.get(
                        "first_air_date") or ""
                    year = rel_date[:4] if rel_date else ""
                    poster = r.get("poster_path")
                    backdrop = r.get("backdrop_path")
                    results.append({
                        "id": str(r.get("id")),
                        "media_type": media_type,
                        "title": title,
                        "year": year,
                        "rating": f"{r.get('vote_average', 0.0):.1f}",
                        "overview": r.get("overview", ""),
                        "poster_url": f"https://image.tmdb.org/t/p/w342{poster}" if poster else "",
                        "backdrop_url": f"https://image.tmdb.org/t/p/w1280{backdrop}" if backdrop else ""
                    })
            except Exception as e:
                results = None
                err = str(e)

            def _done():
                self["info_desc"].setText(self.default_info_desc)
                if results:
                    self.session.open(LukaConnectSearchScreen, results,
                                      f"Trending {media_type.title()}s")
                else:
                    self.session.open(
                        MessageBox, f"Error fetching trending: {err}", MessageBox.TYPE_ERROR, timeout=5)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def open_settings(self):
        self.session.open(LukaConnectSettingsScreen)


class LukaConnectEPGDialog(Screen):
    """
    All EPG List Screen: Loads all cached EPG schedule events from the current
    Live TV channel via eEPGCache (with P/F fallback) and streams online.
    """
    skin = """
    <screen name="LukaConnectEPGDialog" position="center,center" size="1260,760" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="1260,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="1260,60" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,15" size="1200,40" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />

        <widget name="channel_name" position="30,78" size="1200,36" font="Regular;24" foregroundColor="#FFD700" transparent="1" zPosition="2" />

        <widget name="list" position="30,126" size="1200,432" selectionPixmap="{sel_1200_54}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Program Synopsis Box -->
        <eLabel position="30,572" size="1200,98" backgroundColor="#10131A" cornerRadius="12" zPosition="1" />
        <widget name="epg_desc" position="46,580" size="1168,82" font="Regular;20" foregroundColor="#CCCCCC" transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="290,692" size="280,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="290,736" size="280,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="290,692" size="280,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="650,692" size="320,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="650,736" size="320,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="650,692" size="320,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)

        self["header"] = Label("All EPG List - Stream TV Program Online")
        self["channel_name"] = Label("Detecting current channel...")
        self["epg_desc"] = Label("")
        self["key_green"] = Label("Search & Play Online")
        self["key_red"] = Label("Cancel")

        self["list"] = MenuList([], enableWrapAround=True,
                                content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(23)))
        self["list"].l.setItemHeight(scale_coord(54))
        self["list"].onSelectionChanged.append(self.on_event_selection_changed)

        self.events_data = []
        self.load_epg()

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.search_selected_event,
            "green": self.search_selected_event,
            "cancel": self.close,
            "red": self.close
        }, -1)

    def on_event_selection_changed(self):
        sel = self["list"].getCurrent()
        if not sel or not isinstance(sel[0], dict):
            self["epg_desc"].setText("")
            return
        item = sel[0]
        time_str = item.get("time_str") or ""
        desc = item.get("desc") or "No program description available."
        if time_str:
            self["epg_desc"].setText(f"{time_str}\n{desc}")
        else:
            self["epg_desc"].setText(desc)

    def _query_all_epg_events(self, sref, service_info):
        raw_events = []
        now_ts = int(time.time())
        seen = set()

        def _add(ev_id, begin_ts, dur_s, title, short_d, ext_d):
            name = str(title or "").strip()
            if not name:
                return
            b_ts = int(begin_ts or 0)
            d_s = max(0, int(dur_s or 0))
            key = (b_ts, name)
            if key in seen:
                return
            seen.add(key)
            s_desc = str(short_d or "").strip()
            e_desc = str(ext_d or "").strip()
            desc = e_desc if (e_desc and len(e_desc) > len(s_desc)) else (s_desc or e_desc)
            raw_events.append({
                "id": ev_id,
                "begin_ts": b_ts,
                "dur_s": d_s,
                "raw_name": name,
                "desc": desc,
            })

        try:
            from enigma import eEPGCache  # type: ignore
            epgcache = eEPGCache.getInstance()
            if epgcache and sref:
                ref_candidates = []
                full_ref = sref.toString() if hasattr(sref, "toString") else str(sref)
                if full_ref:
                    ref_candidates.append(full_ref)
                    parts = full_ref.split(":")
                    if len(parts) > 10:
                        short_ref = ":".join(parts[:10]) + ":"
                        if short_ref not in ref_candidates:
                            ref_candidates.append(short_ref)

                query_specs = [
                    ("IBDTSE", 0, -1, -1, True),
                    ("IBDTSE", 0, max(0, now_ts - 3600), 10080, True),
                    ("IBDT", 0, -1, -1, False),
                    ("IBDT", 0, now_ts, 1440, False),
                ]
                for refstr in ref_candidates:
                    got_bulk = False
                    for fmt, qtype, start_t, span_m, has_desc in query_specs:
                        try:
                            res = epgcache.lookupEvent([fmt, (refstr, qtype, start_t, span_m)])
                            if not res:
                                continue
                            before = len(raw_events)
                            for evt in res:
                                if not evt or len(evt) < 4:
                                    continue
                                ev_id = evt[0]
                                b_ts = evt[1]
                                d_s = evt[2]
                                title = evt[3]
                                s_d = evt[4] if (has_desc and len(evt) > 4) else ""
                                e_d = evt[5] if (has_desc and len(evt) > 5) else ""
                                _add(ev_id, b_ts, d_s, title, s_d, e_d)
                            if len(raw_events) > before:
                                got_bulk = True
                                break
                        except Exception:
                            continue
                    if got_bulk:
                        break
        except Exception:
            pass

        # Fallback to current/next P/F events if eEPGCache had none
        if not raw_events and service_info:
            for idx in (0, 1):
                try:
                    ev = service_info.getEvent(idx)
                    if ev:
                        _add(
                            ev.getEventId() if hasattr(ev, "getEventId") else idx,
                            ev.getBeginTime(),
                            ev.getDuration(),
                            ev.getEventName(),
                            ev.getShortDescription(),
                            ev.getExtendedDescription(),
                        )
                except Exception:
                    pass

        raw_events.sort(key=lambda x: x["begin_ts"])
        upcoming = [e for e in raw_events if e["begin_ts"] == 0 or (e["begin_ts"] + e["dur_s"]) >= (now_ts - 300)]
        return upcoming or raw_events

    def load_epg(self):
        service = self.session.nav.getCurrentService()
        sref = self.session.nav.getCurrentlyPlayingServiceReference()
        if not service and not sref:
            self["channel_name"].setText("No active TV service playing.")
            self["list"].setList([build_menu_entry(
                "No active TV channel detected", None, item_width=1200, item_height=54)])
            self["epg_desc"].setText("")
            return

        info = service.info() if service else None
        ch_name = info.getName() if info else ""
        if not ch_name and sref and hasattr(sref, "getServiceName"):
            ch_name = sref.getServiceName()
        ch_name = ch_name or "Current Channel"

        self.events_data = self._query_all_epg_events(sref, info)
        if not self.events_data:
            self["channel_name"].setText(f"Channel: {ch_name}")
            self["list"].setList([build_menu_entry(
                "No EPG information found for this channel", None, item_width=1200, item_height=54)])
            self["epg_desc"].setText("")
            return

        now_ts = int(time.time())
        today_ymd = time.localtime(now_ts)[:3]
        menu_items = []
        marked_now = False
        marked_next = False

        self["channel_name"].setText(f"Channel: {ch_name}   ({len(self.events_data)} EPG Events)")
        for ev in self.events_data:
            b_ts = ev["begin_ts"]
            d_s = ev["dur_s"]
            dur_m = d_s // 60
            lt = time.localtime(b_ts) if b_ts else None
            is_today = bool(lt and lt[:3] == today_ymd)

            if b_ts and not marked_now and b_ts <= now_ts < (b_ts + max(1, d_s)):
                tag = "[NOW] "
                marked_now = True
            elif b_ts and not marked_next and b_ts > now_ts and (marked_now or now_ts <= b_ts):
                tag = "[NEXT] "
                marked_next = True
            else:
                tag = ""

            if lt:
                t_hhmm = time.strftime("%H:%M", lt)
                t_label = t_hhmm if is_today else time.strftime("%a %d/%m %H:%M", lt)
                full_t = time.strftime("%a %d/%m  %H:%M", lt)
                end_hhmm = time.strftime("%H:%M", time.localtime(b_ts + d_s)) if d_s else ""
                ev["time_str"] = f"{full_t} - {end_hhmm} ({dur_m} min)" if end_hhmm else f"{full_t} ({dur_m} min)"
            else:
                t_label = "--:--"
                ev["time_str"] = ""

            label = f"{tag}{t_label} ({dur_m}m) - {ev['raw_name']}"
            menu_items.append(build_menu_entry(label, ev, item_width=1200, item_height=54))

        self["list"].setList(menu_items)
        self.on_event_selection_changed()

    def search_selected_event(self):
        sel = self["list"].getCurrent()
        if not sel or not sel[0]:
            return
        raw_val = sel[0]
        event_name = raw_val.get("raw_name") if isinstance(raw_val, dict) else raw_val
        if not event_name:
            return
        clean_name = clean_title_for_search(event_name)
        self["epg_desc"].setText(
            f"Searching online for '{clean_name}', please wait...")

        def _worker():
            results = search_tmdb_multi(clean_name)
            if not results:
                results = search_imdb(clean_name)

            def _done():
                self.on_event_selection_changed()
                if results:
                    self.session.open(LukaConnectSearchScreen,
                                      results, f"Results for: {clean_name}")
                else:
                    self.session.open(
                        MessageBox, f"No online matches found for:\n'{clean_name}'", MessageBox.TYPE_INFO, timeout=5)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()


class LukaConnectSearchScreen(Screen):
    """
    Search results screen with poster previews and details.
    Uses ePicLoad for seamless JPEG/PNG rendering without main thread freeze.
    """
    skin = """
    <screen name="LukaConnectSearchScreen" position="0,0" size="1920,1080" backgroundColor="#10121A" flags="wfNoBorder">
        <eLabel position="0,0" size="1920,1080" backgroundColor="#10121A" zPosition="-3" />

        <!-- Header -->
        <eLabel position="40,30" size="1840,75" backgroundColor="#181D26" cornerRadius="16" zPosition="-1" />
        <widget name="header_title" position="70,48" size="1200,40" font="Regular;30" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="item_count" position="1500,48" size="340,40" font="Regular;26" foregroundColor="#AAAAAA" halign="right" transparent="1" zPosition="2" />

        <!-- Left List -->
        <eLabel position="40,125" size="1050,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="results_list" position="65,155" size="1000,750" selectionPixmap="{sel_1000_75}" scrollbarMode="showNever" transparent="1" zPosition="2" />

        <!-- Right Preview Card -->
        <eLabel position="1120,125" size="760,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="preview_poster" position="1160,165" size="320,480" alphatest="blend" scale="1" cornerRadius="16" zPosition="3" />
        <widget name="detail_title" position="1160,665" size="680,45" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="detail_meta" position="1160,715" size="680,35" font="Regular;22" foregroundColor="#FFD700" transparent="1" zPosition="2" />
        <widget name="detail_overview" position="1160,760" size="680,160" font="Regular;22" foregroundColor="#CCCCCC" transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="70,985" size="250,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="70,1031" size="250,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="70,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="350,985" size="280,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="350,1031" size="280,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="350,985" size="280,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="660,985" size="360,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="660,1031" size="360,6" backgroundColor="#FDD835" cornerRadius="3" zPosition="2" />
        <widget name="key_yellow" position="660,985" size="360,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="1050,985" size="340,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="1050,1031" size="340,6" backgroundColor="#1E88E5" cornerRadius="3" zPosition="2" />
        <widget name="key_blue" position="1050,985" size="340,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, items, header="Search Results", is_favourites=False):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.original_items = list(items)
        self.search_items = list(items)  # Renamed to prevent shadowing Screen.items()
        self.is_favourites = is_favourites
        self.sort_modes = [
            ("default", "Sort: Default"),
            ("year_desc", "Sort: Year (Newest)"),
            ("alpha", "Sort: A - Z"),
        ]
        self.sort_idx = 0

        self["header_title"] = Label(header)
        self["item_count"] = Label(f"{len(self.search_items)} items")

        self["preview_poster"] = Pixmap()
        self["detail_title"] = Label("")
        self["detail_meta"] = Label("")
        self["detail_overview"] = Label("")

        self["key_green"] = Label("Open / Details")
        self["key_red"] = Label("Back")
        self["key_blue"] = Label("Remove Favourite" if is_favourites else "★ Add Favourite")
        self["key_yellow"] = Label(self.sort_modes[0][1])

        self.picload = ePicLoad()
        self.picload.PictureData.get().append(self.paint_poster_cb)

        self["results_list"] = MenuList(
            [], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["results_list"].l.setFont(0, gFont("Regular", scale_coord(28)))
        self["results_list"].l.setFont(1, gFont("Regular", scale_coord(22)))
        self["results_list"].l.setItemHeight(scale_coord(75))

        self._populate_list()
        self["results_list"].onSelectionChanged.append(
            self.on_selection_changed)

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.open_details,
            "green": self.open_details,
            "yellow": self.cycle_sort_mode,
            "blue": self.on_blue_favourite,
            "cancel": self.close_screen,
            "red": self.close_screen
        }, -1)

        self.onLayoutFinish.append(self.on_selection_changed)

    def _apply_sort(self):
        mode, label = self.sort_modes[self.sort_idx]
        self["key_yellow"].setText(label)
        if mode == "year_desc":
            def _year_key(it):
                y = str(it.get("year") or "").strip()
                return (int(y) if y.isdigit() else 0, str(it.get("title") or "").lower())
            self.search_items = sorted(self.original_items, key=_year_key, reverse=True)
        elif mode == "alpha":
            self.search_items = sorted(
                self.original_items,
                key=lambda it: str(it.get("title") or "").strip().lower(),
            )
        else:
            self.search_items = list(self.original_items)
        self._populate_list()
        try:
            self["results_list"].moveToIndex(0)
        except Exception:
            pass
        self.on_selection_changed()

    def cycle_sort_mode(self):
        self.sort_idx = (self.sort_idx + 1) % len(self.sort_modes)
        self._apply_sort()

    def _populate_list(self):
        menu = []
        for it in self.search_items:
            t = it.get("title", "Unknown")
            y = it.get("year", "")
            m_type = it.get("media_type", "movie")
            menu.append(build_search_result_entry(
                t, y, m_type, it, item_width=1000, item_height=75))
        self["results_list"].setList(menu)
        self["item_count"].setText(f"{len(self.search_items)} items")

    def on_blue_favourite(self):
        sel = self["results_list"].getCurrent()
        if not sel:
            return
        it = sel[0]
        if self.is_favourites:
            remove_favourite(it.get("id"), it.get("media_type", "movie"))
            self.original_items = load_favourites()
            self._apply_sort()
            if not self.search_items:
                self["detail_title"].setText("Favourites list is empty.")
                self["detail_meta"].setText("")
                self["detail_overview"].setText("")
            else:
                self.on_selection_changed()
        else:
            now_fav = toggle_favourite(it)
            msg = f"Added '{it.get('title', '')}' to Favourites!" if now_fav else f"Removed '{it.get('title', '')}' from Favourites."
            self.session.open(MessageBox, msg, MessageBox.TYPE_INFO, timeout=2)

    def on_selection_changed(self):
        sel = self["results_list"].getCurrent()
        if not sel:
            return
        it = sel[0]
        self["detail_title"].setText(it.get("title", ""))
        rating = it.get("rating", "")
        year = it.get("year", "")
        m_type = it.get("media_type", "").upper()
        self["detail_meta"].setText(
            f"Type: {m_type}   |   Year: {year}   |   Rating: {rating}")
        self["detail_overview"].setText(it.get("overview", "")[:350])

        poster_url = it.get("poster_url")
        if poster_url:
            download_image_async(poster_url, self._on_poster_ready)

    def _on_poster_ready(self, local_path):
        if local_path and os.path.exists(local_path):
            try:
                sz = self["preview_poster"].instance.size()
                pw = sz.width() if sz else 320
                ph = sz.height() if sz else 480
            except Exception:
                pw, ph = 320, 480
            try:
                self.picload.setPara((pw, ph, 1, 1, False, 1, "#00000000"))
                self.picload.startDecode(local_path)
            except Exception:
                pass

    def paint_poster_cb(self, picInfo=None):
        ptr = self.picload.getData()
        if ptr is not None:
            self["preview_poster"].instance.setPixmap(ptr)
            if hasattr(self["preview_poster"].instance, "setScale"):
                self["preview_poster"].instance.setScale(1)
            self["preview_poster"].show()

    def open_details(self):
        sel = self["results_list"].getCurrent()
        if sel and len(sel) > 0:
            self.session.open(LukaConnectDetailsScreen, sel[0])

    def close_screen(self):
        try:
            del self.picload
        except Exception:
            pass
        self.close()


class LukaConnectDetailsScreen(Screen):
    """
    Detailed View Screen: Plot, Backdrop, Play button for Movies,
    and Season/Episode selector for TV Series.
    Uses asynchronous stream resolution and ePicLoad for seamless loading.
    """
    skin = """
    <screen name="LukaConnectDetailsScreen" position="0,0" size="1920,1080" backgroundColor="#10121A" flags="wfNoBorder">
        <!-- Full-Screen Movie / Episode Backdrop -->
        <widget name="backdrop" position="0,0" size="1920,1080" alphatest="off" scale="1" zPosition="0" />

        <!-- Poster Box -->
        <eLabel position="60,180" size="324,484" backgroundColor="#181D26" cornerRadius="20" zPosition="1" />
        <widget name="poster" position="62,182" size="320,480" alphatest="blend" scale="1" cornerRadius="20" zPosition="2" />

        <!-- Compact Header Frosted Glass Pill for Title & Meta legibility -->
        <ePixmap pixmap="{glass_1440_126_18}" position="420,172" size="1440,126" alphatest="blend" transparent="1" zPosition="1" />
        <widget name="title" position="450,180" size="1380,60" font="Regular;42" foregroundColor="#FFFFFF" transparent="1" zPosition="2" />
        <widget name="meta_info" position="450,248" size="1380,40" font="Regular;26" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />

        <!-- Frosted Glass Synopsis Card -->
        <ePixmap pixmap="{glass_1440_240_20}" position="420,316" size="1440,240" alphatest="blend" transparent="1" zPosition="1" />
        <widget name="overview" position="450,336" size="1380,200" font="Regular;22" foregroundColor="#EAEAEA" transparent="1" zPosition="2" />

        <!-- Frosted Glass Seasons / Action List (exact 3 items: 3 x 65 = 195) -->
        <ePixmap pixmap="{glass_1800_280_20}" position="60,680" size="1800,280" alphatest="blend" transparent="1" zPosition="1" />
        <widget name="sub_header" position="90,695" size="1740,36" font="Regular;26" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="action_list" position="90,742" size="1740,195" selectionPixmap="{sel_1740_65}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Bottom Frosted Glass 3D Action Pill Buttons -->
        <ePixmap pixmap="{glass_250_52_10}" position="70,985" size="250,52" alphatest="blend" transparent="1" zPosition="1" />
        <eLabel position="70,1031" size="250,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="70,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <ePixmap pixmap="{glass_280_52_10}" position="350,985" size="280,52" alphatest="blend" transparent="1" zPosition="1" />
        <eLabel position="350,1031" size="280,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="350,985" size="280,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <ePixmap pixmap="{glass_320_52_10}" position="660,985" size="320,52" alphatest="blend" transparent="1" zPosition="1" />
        <eLabel position="660,1031" size="320,6" backgroundColor="#FDD835" cornerRadius="3" zPosition="2" />
        <widget name="key_yellow" position="660,985" size="320,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <ePixmap pixmap="{glass_360_52_10}" position="1010,985" size="360,52" alphatest="blend" transparent="1" zPosition="1" />
        <eLabel position="1010,1031" size="360,6" backgroundColor="#1E88E5" cornerRadius="3" zPosition="2" />
        <widget name="key_blue" position="1010,985" size="360,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session, item):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self.item = item
        self.media_type = item.get("media_type", "movie")
        self.media_id = item.get("id")
        self._is_resolving = False

        self["backdrop"] = Pixmap()
        self["poster"] = Pixmap()
        self["title"] = Label(item.get("title", ""))
        y = item.get("year", "")
        r = item.get("rating", "")
        self["meta_info"] = Label(
            f"Release Year: {y}   |   TMDb Rating: ★ {r}   |   Type: {self.media_type.upper()}")
        self["overview"] = Label(
            item.get("overview", "No synopsis available."))

        self["key_green"] = Label(
            "Play Stream" if self.media_type == "movie" else "Select")
        self["key_red"] = Label("Back")
        self["key_yellow"] = Label("Choose Quality")
        self["key_blue"] = Label(
            "★ Remove Favourite" if is_favourite(self.media_id, self.media_type) else "★ Add to Favourites")

        self.picload_poster = ePicLoad()
        self.picload_poster.PictureData.get().append(self.paint_poster_cb)

        self.picload_backdrop = ePicLoad()
        self.picload_backdrop.PictureData.get().append(self.paint_backdrop_cb)

        self["action_list"] = MenuList(
            [], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["action_list"].l.setFont(0, gFont("Regular", scale_coord(28)))
        self["action_list"].l.setItemHeight(scale_coord(65))
        self["action_list"].onSelectionChanged.append(self._on_action_selection_changed)

        self._last_backdrop_url = None
        self._ep_preview_timer = eTimer()
        self._ep_preview_timer.callback.append(self._update_selected_preview)

        self.seasons_data = []
        self.episodes_data = []
        self.current_season_num = None
        self._ep_lookup = {}

        if self.media_type == "movie":
            self["sub_header"] = Label("Playback Options")
            self._refresh_movie_actions()
        else:
            self["sub_header"] = Label("Seasons List")
            self.load_seasons()

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.on_select,
            "green": self.on_select,
            "yellow": self.on_yellow_key,
            "blue": self.on_toggle_favourite,
            "cancel": self.close_details,
            "red": self.close_details
        }, -1)

        self["audio_actions"] = ActionMap(["InfobarAudioSelectionActions"], {
            "audioSelection": self.open_audio_lang_selector,
        }, -1)

        self.onLayoutFinish.append(self.load_images)

    def on_toggle_favourite(self):
        now_fav = toggle_favourite(self.item)
        self["key_blue"].setText("★ Remove Favourite" if now_fav else "★ Add to Favourites")
        msg = "Added to Favourites!" if now_fav else "Removed from Favourites."
        self.session.open(MessageBox, msg, MessageBox.TYPE_INFO, timeout=2)

    def open_audio_lang_selector(self):
        try:
            from Screens.ChoiceBox import ChoiceBox
            ensure_config()
            cur_code = get_audio_lang()
            choices = [
                (f"{label}{'  (Current)' if code == cur_code else ''}", code)
                for code, label in AUDIO_LANG_CHOICES
            ]

            def _chosen(sel):
                if not sel or len(sel) < 2:
                    return
                new_code = sel[1]
                try:
                    config.plugins.LukaConnect.audio_lang.value = new_code
                    config.plugins.LukaConnect.save()
                except Exception:
                    pass
                if self.media_type == "movie":
                    cur_idx = self["action_list"].getSelectedIndex()
                    self._refresh_movie_actions(keep_index=cur_idx)
                else:
                    lbl = get_audio_lang_label(new_code)
                    if self.current_season_num is not None:
                        self["sub_header"].setText(f"Season {self.current_season_num} - Episodes  (Audio: {lbl})")
                    else:
                        self["sub_header"].setText(f"Seasons List  (Audio: {lbl})")

            self.session.openWithCallback(
                _chosen,
                ChoiceBox,
                title="Select Preferred Audio Language (Fallback: Default):",
                list=choices,
            )
        except Exception as e:
            log_exception(f"Audio language selector error: {e}")

    def _refresh_movie_actions(self, keep_index=0):
        audio_lbl = get_audio_lang_label()
        self["action_list"].setList([
            build_menu_entry("Play Movie with LukaConnect (Auto Quality)",
                             "play_auto", item_width=1740, item_height=65),
            build_menu_entry("Select Video Quality / Download before Playback",
                             "play_select_quality", item_width=1740, item_height=65),
            build_menu_entry(f"Preferred Audio Language: {audio_lbl}  (Press OK to Change)",
                             "select_audio_lang", item_width=1740, item_height=65),
        ])
        if keep_index > 0:
            try:
                self["action_list"].moveToIndex(keep_index)
            except Exception:
                pass

    def on_yellow_key(self):
        if self.media_type == "movie":
            self.resolve_and_play(prompt_quality=True)
        else:
            sel = self["action_list"].getCurrent()
            if sel and isinstance(sel[0], tuple) and sel[0][0] == "episode":
                self.resolve_and_play(
                    season=self.current_season_num, episode=sel[0][1], prompt_quality=True)

    def load_images(self):
        if self.item.get("poster_url"):
            download_image_async(
                self.item["poster_url"], self._on_poster_ready)
        if self.item.get("backdrop_url"):
            self._set_backdrop_url(self.item["backdrop_url"])
        elif self.media_id:
            def _fetch_bd():
                u = get_tmdb_backdrop_url(self.media_id, self.media_type)
                if u:
                    self.item["backdrop_url"] = u
                    try:
                        from twisted.internet import reactor
                        reactor.callFromThread(self._set_backdrop_url, u)
                    except Exception:
                        self._set_backdrop_url(u)
            t = threading.Thread(target=_fetch_bd)
            t.daemon = True
            t.start()

    def _set_backdrop_url(self, url):
        u = str(url or "").strip()
        if not u or u == self._last_backdrop_url:
            return
        self._last_backdrop_url = u
        download_image_async(u, self._on_backdrop_ready)

    def _on_action_selection_changed(self):
        self._ep_preview_timer.stop()
        self._ep_preview_timer.start(180, True)

    def _update_selected_preview(self):
        if self.media_type != "tv":
            return
        sel = self["action_list"].getCurrent()
        if not sel:
            return
        act = sel[0]
        if isinstance(act, tuple) and act[0] == "episode":
            ep = self._ep_lookup.get(act[1])
            if isinstance(ep, dict):
                ep_ov = ep.get("overview") or self.item.get("overview", "No synopsis available.")
                air = ep.get("air_date")
                rt = ep.get("runtime")
                prefix = f"S{int(self.current_season_num or 1):02d}E{int(act[1]):02d} — {ep.get('title', '')}"
                if air:
                    prefix += f"  ({air})"
                if rt:
                    prefix += f"  [{rt} min]"
                self["overview"].setText(f"{prefix}\n{ep_ov}")
                still = ep.get("still_url") or self.item.get("backdrop_url")
                if still:
                    self._set_backdrop_url(still)
                return
        self["overview"].setText(self.item.get("overview", "No synopsis available."))
        if self.item.get("backdrop_url"):
            self._set_backdrop_url(self.item["backdrop_url"])

    def _on_poster_ready(self, path):
        if path and os.path.exists(path):
            try:
                sz = self["poster"].instance.size()
                pw = sz.width() if sz else 320
                ph = sz.height() if sz else 480
            except Exception:
                pw, ph = 320, 480
            try:
                self.picload_poster.setPara(
                    (pw, ph, 1, 1, False, 1, "#00000000"))
                self.picload_poster.startDecode(path)
            except Exception:
                pass

    def paint_poster_cb(self, picInfo=None):
        ptr = self.picload_poster.getData()
        if ptr is not None:
            self["poster"].instance.setPixmap(ptr)
            if hasattr(self["poster"].instance, "setScale"):
                self["poster"].instance.setScale(1)
            self["poster"].show()

    def _on_backdrop_ready(self, path):
        if path and os.path.exists(path):
            try:
                sz = self["backdrop"].instance.size()
                bw = sz.width() if sz else scale_coord(1920)
                bh = sz.height() if sz else scale_coord(1080)
            except Exception:
                bw, bh = scale_coord(1920), scale_coord(1080)
            try:
                self.picload_backdrop.setPara(
                    (bw, bh, 1, 1, False, 1, "#10121A"))
                self.picload_backdrop.startDecode(path)
            except Exception:
                pass

    def paint_backdrop_cb(self, picInfo=None):
        ptr = self.picload_backdrop.getData()
        if ptr is not None:
            self["backdrop"].instance.setPixmap(ptr)
            if hasattr(self["backdrop"].instance, "setScale"):
                self["backdrop"].instance.setScale(1)
            self["backdrop"].show()

    def load_seasons(self):
        def _worker():
            seasons = get_tv_seasons_and_episodes(self.media_id)
            self.seasons_data = seasons
            menu = []
            for s in seasons:
                name = s.get("name")
                eps = s.get("episode_count")
                s_num = s.get("season_number")
                menu.append(build_menu_entry(
                    f"{name} ({eps} Episodes)", ("season", s_num), item_width=1740, item_height=65))

            def _done():
                self["action_list"].setList(menu)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def load_episodes(self, season_num):
        self.current_season_num = season_num
        self["sub_header"].setText(
            f"Loading Season {season_num} episodes, please wait...")

        def _worker():
            episodes = get_season_episodes_list(self.media_id, season_num)
            self.episodes_data = episodes
            self._ep_lookup = {ep.get("episode_number"): ep for ep in episodes if isinstance(ep, dict)}
            menu = []
            for ep in episodes:
                ep_num = ep.get("episode_number")
                title = ep.get("title")
                menu.append(build_menu_entry(
                    f"Episode {ep_num}: {title}", ("episode", ep_num), item_width=1740, item_height=65))

            def _done():
                self["sub_header"].setText(
                    f"Season {season_num} - Select Episode")
                self["action_list"].setList(menu)
                self._update_selected_preview()

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def on_select(self):
        sel = self["action_list"].getCurrent()
        if not sel:
            return
        action = sel[0]
        if action == "play_auto":
            self.resolve_and_play()
        elif action == "play_select_quality":
            self.resolve_and_play(prompt_quality=True)
        elif action == "select_audio_lang":
            self.open_audio_lang_selector()
        elif isinstance(action, tuple) and action[0] == "season":
            self.load_episodes(action[1])
        elif isinstance(action, tuple) and action[0] == "episode":
            self.resolve_and_play(
                season=self.current_season_num, episode=action[1])

    def resolve_and_play(self, season=None, episode=None, prompt_quality=False):
        if self._is_resolving:
            return
        self._is_resolving = True
        self["sub_header"].setText("Resolving stream, please wait...")

        def _worker():
            try:
                pref_audio = get_audio_lang()
                pref_server, pref_host = get_effective_stream_target()
                log_info("Starting background resolution for media_id=%s, media_type=%s, S=%s, Ep=%s, server=%s, host=%s, audio=%s", self.media_id, self.media_type, season, episode, pref_server, pref_host, pref_audio)
                stream_data = resolve_vsembed(
                    self.media_id, self.media_type, season, episode, server=pref_server, host=pref_host, audio_lang=pref_audio)
                err = None
                log_info("Resolution succeeded: title='%s', variants=%d", stream_data.get("title", ""), len(stream_data.get("variants", [])))
            except Exception as e:
                log_exception(f"Stream resolution error for {self.media_id}")
                stream_data = None
                err = str(e)

            def _on_finish():
                self._is_resolving = False
                self["sub_header"].setText(
                    "Playback Options" if self.media_type == "movie" else "Episodes List")
                if err:
                    self.session.open(
                        MessageBox, f"Stream error:\n{err}", MessageBox.TYPE_ERROR, timeout=6)
                    return
                if not stream_data or not stream_data.get("master_url"):
                    self.session.open(
                        MessageBox, "No stream URLs available for this title.", MessageBox.TYPE_WARNING, timeout=5)
                    return

                poster_u = self.item.get("poster_url") or self.item.get("poster")
                if poster_u:
                    stream_data["poster"] = poster_u
                backdrop_u = self.item.get("backdrop_url") or self.item.get("backdrop")
                if not stream_data.get("backdrop") and backdrop_u:
                    stream_data["backdrop"] = backdrop_u
                if season is not None:
                    stream_data["season"] = season
                if episode is not None:
                    stream_data["episode"] = episode
                if self.episodes_data:
                    stream_data["season_episodes"] = list(self.episodes_data)
                if self.media_type == "tv" and season is not None and episode is not None:
                    base_title = (self.item.get("title") or stream_data.get("title") or "TV Show").strip()
                    se_tag = f"S{int(season):02d}E{int(episode):02d}"
                    if se_tag.lower() not in base_title.lower():
                        stream_data["title"] = f"{base_title} {se_tag}"
                    else:
                        stream_data["title"] = base_title

                if prompt_quality and stream_data.get("variants"):
                    from .player import LukaConnectQualityDialog

                    def _quality_chosen(result):
                        if not result:
                            return
                        action = "stream"
                        v = result
                        if isinstance(result, tuple) and len(result) == 2:
                            action, v = result
                        if not isinstance(v, dict):
                            return
                        if action == "download":
                            from .download_manager import DownloadEngine, LukaConnectDownloadManagerScreen
                            title = stream_data.get("title", "LukaConnect Video")
                            q_lbl = v.get("resolution") or v.get("label", "")
                            dl_title = f"{title} [{q_lbl}]" if q_lbl else title
                            DownloadEngine.add_job(
                                v.get("url"),
                                dl_title,
                                headers=stream_data.get("headers", {}),
                                token=stream_data.get("token", ""),
                                auto_start=True,
                            )
                            self.session.open(LukaConnectDownloadManagerScreen)
                        else:
                            player_cls = get_active_player_class()
                            self.session.open(
                                player_cls, stream_data, initial_variant=v)

                    self.session.openWithCallback(
                        _quality_chosen, LukaConnectQualityDialog, stream_data["variants"], stream_data["master_url"])
                else:
                    player_cls = get_active_player_class()
                    self.session.open(player_cls, stream_data)

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_on_finish)
            except Exception:
                _on_finish()

        t = threading.Thread(target=_worker)
        t.daemon = True
        t.start()

    def close_details(self):
        try:
            self._ep_preview_timer.stop()
        except Exception:
            pass
        try:
            del self.picload_poster
            del self.picload_backdrop
        except Exception:
            pass
        self.close()


def build_settings_entry(label_text, value_text, tag, item_width=840, item_height=58, value_color=0x00E5FF):
    """Formats a 2-column settings row with label on the left and config value aligned on the right."""
    res = [tag]
    left_w = int(item_width * 0.52)
    right_x = left_w + 15
    right_w = item_width - right_x - 20
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(22), 0, scale_coord(left_w), scale_coord(item_height),
        0,
        RT_HALIGN_LEFT | RT_VALIGN_CENTER,
        str(label_text),
        0xD4DCE6,
        0xFFFFFF
    ))
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(right_x), 0, scale_coord(right_w), scale_coord(item_height),
        0,
        RT_HALIGN_RIGHT | RT_VALIGN_CENTER,
        f"<  {value_text}  >",
        value_color,
        value_color
    ))
    return res


class LukaConnectStarsScreen(Screen):
    """90s Hollywood Superstars Movie Collections Browser."""
    skin = """
    <screen name="LukaConnectStarsScreen" position="0,0" size="1920,1080" backgroundColor="#10121A" flags="wfNoBorder">
        <!-- Header Bar -->
        <eLabel position="40,30" size="1840,75" backgroundColor="#181D26" cornerRadius="16" zPosition="-1" />
        <widget name="header_title" position="70,48" size="1200,40" font="Regular;32" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="item_count" position="1400,48" size="440,40" font="Regular;26" foregroundColor="#AAAAAA" halign="right" transparent="1" zPosition="2" />

        <!-- Left Stars List (exact 11 items: 11 x 70 = 770) -->
        <eLabel position="40,125" size="1050,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="stars_list" position="65,150" size="1000,770" selectionPixmap="{sel_1000_70}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Right Star Info Card -->
        <eLabel position="1120,125" size="760,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="star_name" position="1160,180" size="680,55" font="Regular;38" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="star_subtitle" position="1160,250" size="680,40" font="Regular;24" foregroundColor="#FFD700" transparent="1" zPosition="2" />
        <eLabel position="1160,308" size="680,2" backgroundColor="#262E3D" zPosition="2" />
        <widget name="star_highlights" position="1160,335" size="680,320" font="Regular;26" foregroundColor="#EAEAEA" transparent="1" zPosition="2" />
        <widget name="star_status" position="1160,720" size="680,140" font="Regular;22" foregroundColor="#9AA4B2" transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="70,985" size="250,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="70,1031" size="250,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="70,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="350,985" size="340,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="350,1031" size="340,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="350,985" size="340,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self._loading = False

        self["header_title"] = Label("★ 90s Superstars Movie Collections")
        self["item_count"] = Label(f"{len(SUPERSTARS_90S)} Superstars")
        self["star_name"] = Label("")
        self["star_subtitle"] = Label("90s Hollywood Legend")
        self["star_highlights"] = Label("")
        self["star_status"] = Label("Press OK or GREEN to browse this star's top movies.")
        self["key_red"] = Label("Back")
        self["key_green"] = Label("Browse Movies")

        self["stars_list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["stars_list"].l.setFont(0, gFont("Regular", scale_coord(28)))
        self["stars_list"].l.setItemHeight(scale_coord(70))

        entries = []
        for name, person_id, highlights in SUPERSTARS_90S:
            entries.append(
                build_menu_entry(
                    f"★  {name} Movies",
                    (name, person_id, highlights),
                    item_width=980,
                    item_height=70,
                )
            )
        self["stars_list"].setList(entries)
        self["stars_list"].onSelectionChanged.append(self.on_selection_changed)

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.open_star_collection,
            "green": self.open_star_collection,
            "cancel": self.close,
            "red": self.close,
        }, -1)

        self.onLayoutFinish.append(self.on_selection_changed)

    def on_selection_changed(self):
        sel = self["stars_list"].getCurrent()
        if not sel:
            return
        name, _pid, highlights = sel[0]
        self["star_name"].setText(f"{name}")
        self["star_highlights"].setText(f"Iconic 90s Classics:\n\n{highlights}")
        if not self._loading:
            self["star_status"].setText(f"Press OK or GREEN to load {name}'s movie collection.")

    def open_star_collection(self):
        if self._loading:
            return
        sel = self["stars_list"].getCurrent()
        if not sel:
            return
        name, person_id, _highlights = sel[0]
        self._loading = True
        self["star_status"].setText(f"Loading {name} movies from TMDb, please wait...")

        def _worker():
            movies = get_star_movies(person_id, star_name=name)

            def _done():
                self._loading = False
                self["star_status"].setText(f"Press OK or GREEN to load {name}'s movie collection.")
                if movies:
                    self.session.open(LukaConnectSearchScreen, movies, f"★ {name} Movies")
                else:
                    self.session.open(
                        MessageBox,
                        f"Could not load movies for {name}.",
                        MessageBox.TYPE_WARNING,
                        timeout=4,
                    )

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()


class LukaConnectCollectionsScreen(Screen):
    """Best Iconic Movie Collections / Franchises Browser."""
    skin = """
    <screen name="LukaConnectCollectionsScreen" position="0,0" size="1920,1080" backgroundColor="#10121A" flags="wfNoBorder">
        <!-- Header Bar -->
        <eLabel position="40,30" size="1840,75" backgroundColor="#181D26" cornerRadius="16" zPosition="-1" />
        <widget name="header_title" position="70,48" size="1200,40" font="Regular;32" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="item_count" position="1400,48" size="440,40" font="Regular;26" foregroundColor="#AAAAAA" halign="right" transparent="1" zPosition="2" />

        <!-- Left Collections List (exact 11 items: 11 x 70 = 770) -->
        <eLabel position="40,125" size="1050,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="collections_list" position="65,150" size="1000,770" selectionPixmap="{sel_1000_70}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Right Collection Info Card -->
        <eLabel position="1120,125" size="760,820" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="col_name" position="1160,180" size="680,80" font="Regular;36" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="col_subtitle" position="1160,275" size="680,40" font="Regular;24" foregroundColor="#FFD700" transparent="1" zPosition="2" />
        <eLabel position="1160,330" size="680,2" backgroundColor="#262E3D" zPosition="2" />
        <widget name="col_desc" position="1160,360" size="680,300" font="Regular;26" foregroundColor="#EAEAEA" transparent="1" zPosition="2" />
        <widget name="col_status" position="1160,720" size="680,140" font="Regular;22" foregroundColor="#9AA4B2" transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="70,985" size="250,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="70,1031" size="250,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="70,985" size="250,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="350,985" size="340,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="350,1031" size="340,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="350,985" size="340,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)
        self._loading = False

        self["header_title"] = Label("★ Best Movie Collections (Franchises)")
        self["item_count"] = Label(f"{len(BEST_MOVIE_COLLECTIONS)} Collections")
        self["col_name"] = Label("")
        self["col_subtitle"] = Label("Complete Franchise Box Set")
        self["col_desc"] = Label("")
        self["col_status"] = Label("Press OK or GREEN to browse all movies in this collection.")
        self["key_red"] = Label("Back")
        self["key_green"] = Label("Open Collection")

        self["collections_list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["collections_list"].l.setFont(0, gFont("Regular", scale_coord(28)))
        self["collections_list"].l.setItemHeight(scale_coord(70))

        entries = []
        for name, col_id, desc in BEST_MOVIE_COLLECTIONS:
            entries.append(
                build_menu_entry(
                    f"★  {name}",
                    (name, col_id, desc),
                    item_width=980,
                    item_height=70,
                )
            )
        self["collections_list"].setList(entries)
        self["collections_list"].onSelectionChanged.append(self.on_selection_changed)

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
            "ok": self.open_collection,
            "green": self.open_collection,
            "cancel": self.close,
            "red": self.close,
        }, -1)

        self.onLayoutFinish.append(self.on_selection_changed)

    def on_selection_changed(self):
        sel = self["collections_list"].getCurrent()
        if not sel:
            return
        name, _cid, desc = sel[0]
        self["col_name"].setText(name)
        self["col_desc"].setText(desc)
        if not self._loading:
            self["col_status"].setText(f"Press OK or GREEN to load all movies in {name}.")

    def open_collection(self):
        if self._loading:
            return
        sel = self["collections_list"].getCurrent()
        if not sel:
            return
        name, col_id, _desc = sel[0]
        self._loading = True
        self["col_status"].setText(f"Loading {name} from TMDb, please wait...")

        def _worker():
            movies = get_collection_movies(col_id, collection_name=name)

            def _done():
                self._loading = False
                self["col_status"].setText(f"Press OK or GREEN to load all movies in {name}.")
                if movies:
                    self.session.open(LukaConnectSearchScreen, movies, f"★ {name}")
                else:
                    self.session.open(
                        MessageBox,
                        f"Could not load movies for {name}.",
                        MessageBox.TYPE_WARNING,
                        timeout=4,
                    )

            try:
                from twisted.internet import reactor
                reactor.callFromThread(_done)
            except Exception:
                _done()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()


class LukaConnectAboutDialog(Screen):
    """Plugin Info / About dialog opened via the INFO button on the main screen."""
    skin = """
    <screen name="LukaConnectAboutDialog" position="center,center" size="820,480" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="820,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="820,65" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,16" size="760,42" font="Regular;30" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />

        <widget name="plugin_name" position="35,90" size="750,36" font="Regular;26" foregroundColor="#FFFFFF" transparent="1" zPosition="2" />
        <widget name="plugin_version" position="35,132" size="750,32" font="Regular;22" foregroundColor="{theme_hex}" transparent="1" zPosition="2" />
        <widget name="plugin_desc" position="35,178" size="750,130" font="Regular;22" foregroundColor="#D0D8E5" transparent="1" zPosition="2" />
        <eLabel position="35,320" size="750,2" backgroundColor="#262E3D" zPosition="2" />
        <widget name="plugin_author" position="35,336" size="370,34" font="Regular;24" foregroundColor="#FFD700" transparent="1" halign="left" zPosition="2" />
        <widget name="plugin_year" position="415,336" size="370,34" font="Regular;24" foregroundColor="#FFD700" transparent="1" halign="right" zPosition="2" />

        <!-- Close Pill Button -->
        <eLabel position="295,400" size="230,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="295,444" size="230,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="295,400" size="230,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)

        self["header"] = Label("Plugin Information")
        self["plugin_name"] = Label("Plugin Name:  LukaConnect")
        self["plugin_version"] = Label(f"Version:  v{PLUGIN_VERSION}")
        self["plugin_desc"] = Label(
            "Description:  Modern Enigma2 movies & TV series streaming plugin "
            "with TMDb & IMDb search, All EPG List streamer, multi-quality HLS playback, "
            "custom themes, selectable player infobars, and SubsSupportPro integration."
        )
        self["plugin_author"] = Label("Author:  MNASR")
        self["plugin_year"] = Label("Year:  2026")
        self["key_red"] = Label("Close")

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions", "EPGSelectActions"], {
            "ok": self.close,
            "cancel": self.close,
            "red": self.close,
            "info": self.close,
        }, -1)


class LukaConnectSettingsScreen(Screen):
    """
    Settings screen for skin theme accent color, player infobar style, movie logo options,
    subtitle styling (color, size, position, system font), and default quality,
    with config values aligned cleanly on the right.
    """
    skin = """
    <screen name="LukaConnectSettingsScreen" position="center,center" size="940,710" backgroundColor="#151722" flags="wfNoBorder">
        <eLabel position="0,0" size="940,5" backgroundColor="{theme_hex}" zPosition="1" />
        <eLabel position="0,5" size="940,60" backgroundColor="#10131A" zPosition="1" />
        <widget name="header" position="30,15" size="880,40" font="Regular;28" foregroundColor="{theme_hex}" transparent="1" halign="left" valign="center" zPosition="2" />

        <widget name="list" position="30,80" size="880,486" selectionPixmap="{sel_880_54}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <widget name="hint" position="30,582" size="880,30" font="Regular;20" foregroundColor="#9AA4B2" transparent="1" halign="center" valign="center" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="205,630" size="240,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="205,674" size="240,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="205,630" size="240,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="495,630" size="240,50" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="495,674" size="240,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="495,630" size="240,44" font="Regular;22" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        ensure_config()
        self.skin = get_adapted_skin(self.skin)

        self["header"] = Label("LukaConnect Settings & Themes")
        self["hint"] = Label("LEFT / RIGHT: Change Option   |   OK / GREEN: Save   |   RED / EXIT: Cancel")
        self["key_green"] = Label("Save & Apply")
        self["key_red"] = Label("Cancel")

        self.theme_keys = [k for k, _ in THEME_CHOICES]
        self.theme_labels = dict(THEME_CHOICES)
        self.bg_keys = [k for k, _ in BG_COLOR_CHOICES]
        self.bg_labels = dict(BG_COLOR_CHOICES)
        self.player_type_keys = [k for k, _ in PLAYER_TYPE_CHOICES]
        self.player_type_labels = dict(PLAYER_TYPE_CHOICES)
        self.infobar_keys = [k for k, _ in INFOBAR_STYLE_CHOICES]
        self.infobar_labels = dict(INFOBAR_STYLE_CHOICES)
        self.logo_pos_keys = [k for k, _ in LOGO_POSITION_CHOICES]
        self.logo_pos_labels = dict(LOGO_POSITION_CHOICES)
        self.stream_server_keys = [k for k, _ in STREAM_SERVER_CHOICES]
        self.stream_server_labels = dict(STREAM_SERVER_CHOICES)
        self.stream_host_keys = [k for k, _ in STREAM_HOST_CHOICES]
        self.stream_host_labels = dict(STREAM_HOST_CHOICES)
        self.audio_lang_keys = [k for k, _ in AUDIO_LANG_CHOICES]
        self.audio_lang_labels = dict(AUDIO_LANG_CHOICES)
        self.sub_lang_keys = [k for k, _ in SUB_LANG_CHOICES]
        self.sub_lang_labels = dict(SUB_LANG_CHOICES)
        self.sub_color_keys = [k for k, _ in SUB_COLOR_CHOICES]
        self.sub_color_labels = dict(SUB_COLOR_CHOICES)
        self.sub_size_keys = [k for k, _ in SUB_SIZE_CHOICES]
        self.sub_size_labels = dict(SUB_SIZE_CHOICES)
        self.sub_pos_keys = [k for k, _ in SUB_POS_CHOICES]
        self.sub_pos_labels = dict(SUB_POS_CHOICES)
        sys_fonts = get_available_system_fonts()
        self.sub_font_keys = [k for k, _ in sys_fonts]
        self.sub_font_labels = dict(sys_fonts)
        self.sub_bg_trans_keys = [k for k, _ in SUB_BG_TRANS_CHOICES]
        self.sub_bg_trans_labels = dict(SUB_BG_TRANS_CHOICES)
        self.sub_outline_keys = [k for k, _ in SUB_OUTLINE_CHOICES]
        self.sub_outline_labels = dict(SUB_OUTLINE_CHOICES)
        self.sub_outline_color_keys = [k for k, _ in SUB_OUTLINE_COLOR_CHOICES]
        self.sub_outline_color_labels = dict(SUB_OUTLINE_COLOR_CHOICES)
        self.quality_choices = [
            ("auto", "Auto (Best)"),
            ("1080p", "1080p FHD"),
            ("720p", "720p HD"),
            ("480p", "480p SD"),
        ]
        self.quality_keys = [k for k, _ in self.quality_choices]
        self.quality_labels = dict(self.quality_choices)

        try:
            self.theme_val = config.plugins.LukaConnect.theme.value
            if self.theme_val not in self.theme_keys:
                self.theme_val = "cyan"
        except Exception:
            self.theme_val = "cyan"

        try:
            self.bg_val = config.plugins.LukaConnect.bg_color.value
            if self.bg_val not in self.bg_keys:
                self.bg_val = "midnight"
        except Exception:
            self.bg_val = "midnight"

        try:
            self.player_type_val = config.plugins.LukaConnect.player_type.value
            if self.player_type_val not in self.player_type_keys:
                self.player_type_val = "modern"
        except Exception:
            self.player_type_val = "modern"

        try:
            self.infobar_val = config.plugins.LukaConnect.infobar_style.value
            if self.infobar_val not in self.infobar_keys:
                self.infobar_val = "modern"
        except Exception:
            self.infobar_val = "modern"

        try:
            self.show_logo_val = bool(config.plugins.LukaConnect.show_logo.value)
        except Exception:
            self.show_logo_val = True

        try:
            self.logo_pos_val = config.plugins.LukaConnect.logo_position.value
            if self.logo_pos_val not in self.logo_pos_keys:
                self.logo_pos_val = "top_right"
        except Exception:
            self.logo_pos_val = "top_right"

        try:
            self.stream_server_val = config.plugins.LukaConnect.stream_server.value
            if self.stream_server_val not in self.stream_server_keys:
                self.stream_server_val = "auto"
        except Exception:
            self.stream_server_val = "auto"

        try:
            self.stream_host_val = config.plugins.LukaConnect.stream_host.value
            if self.stream_host_val not in self.stream_host_keys:
                self.stream_host_val = "auto"
        except Exception:
            self.stream_host_val = "auto"

        try:
            self.audio_lang_val = config.plugins.LukaConnect.audio_lang.value
            if self.audio_lang_val not in self.audio_lang_keys:
                self.audio_lang_val = "en"
        except Exception:
            self.audio_lang_val = "en"

        try:
            self.sub_lang_val = config.plugins.LukaConnect.sub_lang.value
            if self.sub_lang_val not in self.sub_lang_keys:
                self.sub_lang_val = "ar"
        except Exception:
            self.sub_lang_val = "ar"

        try:
            self.sub_color_val = config.plugins.LukaConnect.sub_color.value
            if self.sub_color_val not in self.sub_color_keys:
                self.sub_color_val = "#FFFF00"
        except Exception:
            self.sub_color_val = "#FFFF00"

        try:
            self.sub_size_val = str(config.plugins.LukaConnect.sub_size.value)
            if self.sub_size_val not in self.sub_size_keys:
                self.sub_size_val = "42"
        except Exception:
            self.sub_size_val = "42"

        try:
            self.sub_pos_val = str(config.plugins.LukaConnect.sub_pos.value)
            if self.sub_pos_val not in self.sub_pos_keys:
                self.sub_pos_val = "60"
        except Exception:
            self.sub_pos_val = "60"

        try:
            self.sub_font_val = config.plugins.LukaConnect.sub_font.value
            if self.sub_font_val not in self.sub_font_keys:
                self.sub_font_val = "Regular"
        except Exception:
            self.sub_font_val = "Regular"

        try:
            self.sub_bg_val = bool(config.plugins.LukaConnect.sub_bg.value)
        except Exception:
            self.sub_bg_val = False

        try:
            self.sub_bg_trans_val = str(config.plugins.LukaConnect.sub_bg_trans.value)
            if self.sub_bg_trans_val not in self.sub_bg_trans_keys:
                self.sub_bg_trans_val = "40"
        except Exception:
            self.sub_bg_trans_val = "40"

        try:
            self.sub_outline_val = str(config.plugins.LukaConnect.sub_outline.value)
            if self.sub_outline_val not in self.sub_outline_keys:
                self.sub_outline_val = "0"
        except Exception:
            self.sub_outline_val = "0"

        try:
            self.sub_outline_color_val = str(config.plugins.LukaConnect.sub_outline_color.value)
            if self.sub_outline_color_val not in self.sub_outline_color_keys:
                self.sub_outline_color_val = "#000000"
        except Exception:
            self.sub_outline_color_val = "#000000"

        try:
            self.quality_val = config.plugins.LukaConnect.preferred_quality.value
            if self.quality_val not in self.quality_keys:
                self.quality_val = "auto"
        except Exception:
            self.quality_val = "auto"

        self["list"] = MenuList([], enableWrapAround=True,
                                content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(23)))
        self["list"].l.setItemHeight(scale_coord(54))

        self.update_list()

        self["actions"] = ActionMap(["OkCancelActions", "ColorActions", "DirectionActions"], {
            "ok": self.save,
            "green": self.save,
            "cancel": self.close,
            "red": self.close,
            "left": self.change_left,
            "right": self.change_right
        }, -1)

    def _hex_to_int(self, hex_str):
        try:
            return int(hex_str.lstrip("#"), 16)
        except Exception:
            return 0x00E5FF

    def _readable_color_int(self, hex_str, fallback_int):
        val = self._hex_to_int(hex_str)
        r = (val >> 16) & 0xFF
        g = (val >> 8) & 0xFF
        b = val & 0xFF
        if (0.299 * r + 0.587 * g + 0.114 * b) < 85:
            return fallback_int
        return val

    def update_list(self, keep_index=None):
        accent_hex = THEME_COLORS.get(self.theme_val, THEME_COLORS["cyan"])["hex"]
        accent_int = self._hex_to_int(accent_hex)
        sub_color_int = self._hex_to_int(self.sub_color_val)
        default_val_int = self._hex_to_int(get_theme_hex())
        row_w, row_h = 850, 54

        items = [
            build_settings_entry(
                "Theme Accent Color",
                self.theme_labels.get(self.theme_val, self.theme_val.title()),
                "theme",
                item_width=row_w,
                item_height=row_h,
                value_color=accent_int,
            ),
            build_settings_entry(
                "Background Color",
                self.bg_labels.get(self.bg_val, "Midnight Dark"),
                "bg_color",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
            build_settings_entry(
                "Player Type",
                self.player_type_labels.get(self.player_type_val, "Modern Player"),
                "player_type",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
        ]
        if self.player_type_val == "classic":
            items.append(
                build_settings_entry(
                    "Player Infobar Style",
                    self.infobar_labels.get(self.infobar_val, self.infobar_val.title()),
                    "infobar_style",
                    item_width=row_w,
                    item_height=row_h,
                    value_color=default_val_int,
                )
            )
        items.append(
            build_settings_entry(
                "Show Logo with Infobar",
                "YES" if self.show_logo_val else "NO",
                "show_logo",
                item_width=row_w,
                item_height=row_h,
                value_color=0x76FF03 if self.show_logo_val else 0xFF5252,
            )
        )
        if self.show_logo_val:
            items.append(
                build_settings_entry(
                    "Logo Position",
                    self.logo_pos_labels.get(self.logo_pos_val, "Top Right"),
                    "logo_position",
                    item_width=row_w,
                    item_height=row_h,
                    value_color=default_val_int,
                )
            )
        items.append(
            build_settings_entry(
                "Stream Server",
                self.stream_server_labels.get(self.stream_server_val, "Default (Auto Best)"),
                "stream_server",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            )
        )
        if self.stream_server_val == "auto" or is_multi_host_server(self.stream_server_val):
            items.append(
                build_settings_entry(
                    "Hosting Site",
                    self.stream_host_labels.get(self.stream_host_val, "Default (Auto Best)"),
                    "stream_host",
                    item_width=row_w,
                    item_height=row_h,
                    value_color=default_val_int,
                )
            )
        items.extend([
            build_settings_entry(
                "Preferred Audio Language",
                self.audio_lang_labels.get(self.audio_lang_val, "English"),
                "audio_lang",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
            build_settings_entry(
                "Subtitle Language",
                self.sub_lang_labels.get(self.sub_lang_val, "Arabic"),
                "sub_lang",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
            build_settings_entry(
                "Subtitle Color",
                self.sub_color_labels.get(self.sub_color_val, "Yellow"),
                "sub_color",
                item_width=row_w,
                item_height=row_h,
                value_color=sub_color_int,
            ),
            build_settings_entry(
                "Subtitle Font Size",
                self.sub_size_labels.get(self.sub_size_val, f"{self.sub_size_val} px"),
                "sub_size",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
            build_settings_entry(
                "Subtitle Position",
                self.sub_pos_labels.get(self.sub_pos_val, f"{self.sub_pos_val} px"),
                "sub_pos",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
            build_settings_entry(
                "Subtitle Font Type",
                self.sub_font_labels.get(self.sub_font_val, "Default (Regular)"),
                "sub_font",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            ),
            build_settings_entry(
                "Subtitle Outline",
                self.sub_outline_labels.get(self.sub_outline_val, "Off"),
                "sub_outline",
                item_width=row_w,
                item_height=row_h,
                value_color=0x76FF03 if self.sub_outline_val != "0" else 0xFF5252,
            ),
        ])
        if self.sub_outline_val != "0":
            items.append(
                build_settings_entry(
                    "Subtitle Outline Color",
                    self.sub_outline_color_labels.get(self.sub_outline_color_val, "Pitch Black"),
                    "sub_outline_color",
                    item_width=row_w,
                    item_height=row_h,
                    value_color=self._readable_color_int(self.sub_outline_color_val, default_val_int),
                )
            )
        items.append(
            build_settings_entry(
                "Subtitle Background",
                "YES" if self.sub_bg_val else "NO",
                "sub_bg",
                item_width=row_w,
                item_height=row_h,
                value_color=0x76FF03 if self.sub_bg_val else 0xFF5252,
            )
        )
        if self.sub_bg_val:
            items.append(
                build_settings_entry(
                    "Subtitle BG Transparency",
                    self.sub_bg_trans_labels.get(self.sub_bg_trans_val, f"{self.sub_bg_trans_val}%"),
                    "sub_bg_trans",
                    item_width=row_w,
                    item_height=row_h,
                    value_color=default_val_int,
                )
            )
        items.append(
            build_settings_entry(
                "Default Stream Quality",
                self.quality_labels.get(self.quality_val, self.quality_val.upper()),
                "quality",
                item_width=row_w,
                item_height=row_h,
                value_color=default_val_int,
            )
        )
        self["list"].setList(items)
        if keep_index is not None:
            try:
                self["list"].moveToIndex(min(keep_index, len(items) - 1))
            except Exception:
                pass

    def change_left(self):
        self._toggle_setting(-1)

    def change_right(self):
        self._toggle_setting(1)

    def _toggle_setting(self, delta):
        sel = self["list"].getCurrent()
        if not sel:
            return
        cur_idx = self["list"].getSelectedIndex()
        tag = sel[0]
        if tag == "theme":
            idx = (self.theme_keys.index(self.theme_val) + delta) % len(self.theme_keys)
            self.theme_val = self.theme_keys[idx]
        elif tag == "bg_color":
            idx = (self.bg_keys.index(self.bg_val) + delta) % len(self.bg_keys)
            self.bg_val = self.bg_keys[idx]
        elif tag == "player_type":
            idx = (self.player_type_keys.index(self.player_type_val) + delta) % len(self.player_type_keys)
            self.player_type_val = self.player_type_keys[idx]
        elif tag == "infobar_style":
            idx = (self.infobar_keys.index(self.infobar_val) + delta) % len(self.infobar_keys)
            self.infobar_val = self.infobar_keys[idx]
        elif tag == "show_logo":
            self.show_logo_val = not self.show_logo_val
        elif tag == "logo_position":
            idx = (self.logo_pos_keys.index(self.logo_pos_val) + delta) % len(self.logo_pos_keys)
            self.logo_pos_val = self.logo_pos_keys[idx]
        elif tag == "stream_server":
            idx = (self.stream_server_keys.index(self.stream_server_val) + delta) % len(self.stream_server_keys)
            self.stream_server_val = self.stream_server_keys[idx]
        elif tag == "stream_host":
            idx = (self.stream_host_keys.index(self.stream_host_val) + delta) % len(self.stream_host_keys)
            self.stream_host_val = self.stream_host_keys[idx]
        elif tag == "audio_lang":
            idx = (self.audio_lang_keys.index(self.audio_lang_val) + delta) % len(self.audio_lang_keys)
            self.audio_lang_val = self.audio_lang_keys[idx]
        elif tag == "sub_lang":
            idx = (self.sub_lang_keys.index(self.sub_lang_val) + delta) % len(self.sub_lang_keys)
            self.sub_lang_val = self.sub_lang_keys[idx]
        elif tag == "sub_color":
            idx = (self.sub_color_keys.index(self.sub_color_val) + delta) % len(self.sub_color_keys)
            self.sub_color_val = self.sub_color_keys[idx]
        elif tag == "sub_size":
            idx = (self.sub_size_keys.index(self.sub_size_val) + delta) % len(self.sub_size_keys)
            self.sub_size_val = self.sub_size_keys[idx]
        elif tag == "sub_pos":
            idx = (self.sub_pos_keys.index(self.sub_pos_val) + delta) % len(self.sub_pos_keys)
            self.sub_pos_val = self.sub_pos_keys[idx]
        elif tag == "sub_font":
            idx = (self.sub_font_keys.index(self.sub_font_val) + delta) % len(self.sub_font_keys)
            self.sub_font_val = self.sub_font_keys[idx]
        elif tag == "sub_outline":
            idx = (self.sub_outline_keys.index(self.sub_outline_val) + delta) % len(self.sub_outline_keys)
            self.sub_outline_val = self.sub_outline_keys[idx]
        elif tag == "sub_outline_color":
            idx = (self.sub_outline_color_keys.index(self.sub_outline_color_val) + delta) % len(self.sub_outline_color_keys)
            self.sub_outline_color_val = self.sub_outline_color_keys[idx]
        elif tag == "sub_bg":
            self.sub_bg_val = not self.sub_bg_val
        elif tag == "sub_bg_trans":
            idx = (self.sub_bg_trans_keys.index(self.sub_bg_trans_val) + delta) % len(self.sub_bg_trans_keys)
            self.sub_bg_trans_val = self.sub_bg_trans_keys[idx]
        elif tag == "quality":
            idx = (self.quality_keys.index(self.quality_val) + delta) % len(self.quality_keys)
            self.quality_val = self.quality_keys[idx]
        self.update_list(keep_index=cur_idx)

    def save(self):
        ensure_config()
        try:
            config.plugins.LukaConnect.theme.value = self.theme_val
            config.plugins.LukaConnect.bg_color.value = self.bg_val
            config.plugins.LukaConnect.player_type.value = self.player_type_val
            config.plugins.LukaConnect.infobar_style.value = self.infobar_val
            config.plugins.LukaConnect.show_logo.value = self.show_logo_val
            config.plugins.LukaConnect.logo_position.value = self.logo_pos_val
            config.plugins.LukaConnect.stream_server.value = self.stream_server_val
            config.plugins.LukaConnect.stream_host.value = self.stream_host_val
            config.plugins.LukaConnect.audio_lang.value = self.audio_lang_val
            config.plugins.LukaConnect.sub_lang.value = self.sub_lang_val
            config.plugins.LukaConnect.sub_color.value = self.sub_color_val
            config.plugins.LukaConnect.sub_size.value = self.sub_size_val
            config.plugins.LukaConnect.sub_pos.value = self.sub_pos_val
            config.plugins.LukaConnect.sub_font.value = self.sub_font_val
            config.plugins.LukaConnect.sub_outline.value = self.sub_outline_val
            config.plugins.LukaConnect.sub_outline_color.value = self.sub_outline_color_val
            config.plugins.LukaConnect.sub_bg.value = self.sub_bg_val
            config.plugins.LukaConnect.sub_bg_trans.value = self.sub_bg_trans_val
            config.plugins.LukaConnect.preferred_quality.value = self.quality_val
            config.plugins.LukaConnect.save()
        except Exception as e:
            print("[LukaConnect] Error saving configuration:", e)
        self.session.openWithCallback(
            lambda ret=None: self.close(),
            MessageBox,
            "Settings successfully saved!",
            MessageBox.TYPE_INFO,
            timeout=3,
        )
