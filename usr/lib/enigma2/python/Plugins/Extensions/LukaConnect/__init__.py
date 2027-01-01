# -*- coding: utf-8 -*-
"""
LukaConnect Plugin Package initialization.
Initializes configuration subsections and settings for LukaConnect.
"""

# Export DEBUG flag and logging helpers from logger module
from .logger import (  # noqa: F401
    DEBUG,
    log,
    log_debug,
    log_info,
    log_warn,
    log_error,
    log_exception,
)

try:
    from Components.config import ConfigSelection, ConfigSubsection, ConfigYesNo, config
    from .res_utils import (
        AUDIO_LANG_CHOICES,
        BG_COLOR_CHOICES,
        INFOBAR_STYLE_CHOICES,
        LOGO_POSITION_CHOICES,
        PLAYER_TYPE_CHOICES,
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
        get_available_system_fonts,
    )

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
    # Running outside Enigma2 environment (e.g. CLI tests)
    pass
