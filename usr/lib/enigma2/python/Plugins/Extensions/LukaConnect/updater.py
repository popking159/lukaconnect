# -*- coding: utf-8 -*-
"""
updater.py - Online update checking and installation mixin for LukaConnect.
Checks remote update.json asynchronously, updates the update_status label widget,
and prompts the user to install if a newer version is detected.
"""

import json
import os
import re
import ssl
import threading
import time
import urllib.request

try:
    from twisted.internet import reactor  # type: ignore
except ImportError:
    reactor = None

try:
    from enigma import gRGB  # type: ignore
except ImportError:
    gRGB = None

from .logger import log_info, log_warn
from .res_utils import PLUGIN_VERSION

PLUGIN_NAME = "LukaConnect"
UPDATE_JSON_URL = "https://raw.githubusercontent.com/popking159/lukaconnect/main/update.json"
UPDATE_GITHUB_URL = "https://github.com/popking159/lukaconnect/blob/main/update.json"
DEFAULT_INSTALLER_URL = "https://raw.githubusercontent.com/popking159/lukaconnect/main/myinstaller.sh"

LATEST_UPDATE_INFO = None
LAST_CHECK_TIME = 0
PROMPTED_UPDATE_VERSION = None


def get_raw_update_url(url=None):
    target = url or UPDATE_JSON_URL
    if "github.com" in target and "/blob/" in target:
        return target.replace("github.com", "raw.githubusercontent.com").replace("/blob/", "/")
    return target


def parse_version(v_str):
    if not v_str:
        return (0,)
    v_clean = str(v_str).lstrip("vV").strip()
    parts = []
    for num in re.findall(r"\d+", v_clean):
        try:
            parts.append(int(num))
        except ValueError:
            pass
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts) if parts else (0,)


def is_newer_version(remote_v, local_v):
    """Returns True only if remote_v is strictly newer than local_v after zero normalization."""
    return parse_version(remote_v) > parse_version(local_v)


def safe_call_from_thread(func, *args, **kwargs):
    if reactor and hasattr(reactor, "callFromThread"):
        reactor.callFromThread(func, *args, **kwargs)
    else:
        try:
            func(*args, **kwargs)
        except Exception as e:
            log_warn("[Update] Call from thread error: %s", e)


class OnlineUpdateMixin(object):
    """
    Online update checking and installation mixin matching LukaTV.
    Checks remote update.json asynchronously, updates the update_status label widget,
    and prompts the user to install if a newer version is detected.
    """

    def init_update_widget(self):
        from Components.Label import Label
        self["update_status"] = Label("")
        self.update_info = LATEST_UPDATE_INFO

    def start_online_update_check(self, force=False):
        now = time.time()
        if not force and LATEST_UPDATE_INFO and (now - LAST_CHECK_TIME < 600):
            self.update_info = LATEST_UPDATE_INFO
            self._apply_cached_update_status()
            return

        self._safe_update_status("Checking update...", (0, 229, 255))
        threading.Thread(
            target=self._check_online_update,
            args=(force,),
            daemon=True,
        ).start()

    def _safe_update_status(self, text, rgb=None):
        if not getattr(self, "session", None) or "update_status" not in self:
            return
        try:
            self["update_status"].setText(text)
            if rgb and gRGB and getattr(self["update_status"], "instance", None):
                self["update_status"].instance.setForegroundColor(gRGB(*rgb))
        except Exception:
            pass

    def _apply_cached_update_status(self):
        if not self.update_info:
            return
        remote_version = str(self.update_info.get("version", "")).strip()
        if not remote_version:
            self._safe_update_status("Up to date", (0, 230, 118))
            return

        if is_newer_version(remote_version, PLUGIN_VERSION):
            self._safe_update_status(
                f"Update available: v{remote_version}", (255, 214, 0)
            )
        else:
            self._safe_update_status("Up to date", (0, 230, 118))

    def _check_online_update(self, manual=False):
        global LAST_CHECK_TIME
        url = get_raw_update_url(UPDATE_JSON_URL)
        try:
            ctx = None
            try:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            except Exception:
                pass

            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    "Cache-Control": "no-cache",
                    "Pragma": "no-cache",
                },
            )
            if ctx:
                resp = urllib.request.urlopen(req, timeout=10, context=ctx)
            else:
                resp = urllib.request.urlopen(req, timeout=10)

            raw_text = resp.read().decode("utf-8", "ignore")
            data = json.loads(raw_text)
            LAST_CHECK_TIME = time.time()
            safe_call_from_thread(self._handle_update_response, data, manual)
        except Exception as e:
            log_warn("[Update] Online update check error: %s", e)
            safe_call_from_thread(self._handle_update_error, str(e), manual)

    def _handle_update_response(self, data, manual=False):
        global LATEST_UPDATE_INFO, PROMPTED_UPDATE_VERSION
        if not isinstance(data, dict):
            self._safe_update_status("")
            return

        remote_version = str(data.get("version", "")).strip()
        changelog = str(data.get("changelog", "")).strip()
        script_url = str(data.get("script_url", "")).strip()

        self.update_info = {
            "version": remote_version,
            "changelog": changelog,
            "script_url": script_url,
        }
        LATEST_UPDATE_INFO = self.update_info

        if not remote_version:
            self._safe_update_status("Up to date", (0, 230, 118))
            if manual:
                self.show_update_info()
            return

        if is_newer_version(remote_version, PLUGIN_VERSION):
            self._safe_update_status(
                f"Update available: v{remote_version}", (255, 214, 0)
            )
            if manual or PROMPTED_UPDATE_VERSION != remote_version:
                PROMPTED_UPDATE_VERSION = remote_version
                msg = (
                    f"New update available for {PLUGIN_NAME}!\n\n"
                    f"• Current Version: v{PLUGIN_VERSION}\n"
                    f"• Latest Version: v{remote_version}\n\n"
                )
                if changelog:
                    msg += f"What's New:\n{changelog}\n\n"
                msg += "Do you want to install this update now?"

                from Screens.MessageBox import MessageBox
                self.session.openWithCallback(
                    self._on_update_prompt_answer,
                    MessageBox,
                    msg,
                    MessageBox.TYPE_YESNO,
                )
        else:
            self._safe_update_status("Up to date", (0, 230, 118))
            if manual:
                self.show_update_info()

    def _on_update_prompt_answer(self, confirmed):
        if confirmed:
            self._install_online_update()
        else:
            if self.update_info and self.update_info.get("version"):
                self._safe_update_status(
                    f"Update available: v{self.update_info['version']}", (255, 214, 0)
                )

    def _handle_update_error(self, err_msg, manual=False):
        self._safe_update_status("")
        if manual:
            from Screens.MessageBox import MessageBox
            self.session.open(
                MessageBox,
                f"Could not check for updates:\n{err_msg}",
                MessageBox.TYPE_WARNING,
                timeout=5,
            )

    def _install_online_update(self):
        script_url = ""
        if self.update_info:
            script_url = self.update_info.get("script_url") or ""
        if not script_url:
            script_url = DEFAULT_INSTALLER_URL

        cmd = f"wget --no-check-certificate -qO - {script_url} | /bin/sh"
        log_info("[Update] Running online update: %s", cmd)

        from Screens.MessageBox import MessageBox
        try:
            from Screens.Console import Console
            self.session.openWithCallback(
                self._on_update_finished,
                Console,
                title=f"Updating {PLUGIN_NAME}",
                cmdlist=[cmd],
                closeOnSuccess=False,
            )
        except Exception as e:
            log_warn("[Update] Screens.Console not available, running fallback: %s", e)
            self._safe_update_status("Installing update...", (255, 214, 0))

            def _run():
                ret = os.system(cmd)

                def _done():
                    if ret == 0:
                        self.session.open(
                            MessageBox,
                            f"{PLUGIN_NAME} updated successfully!\nPlease restart Enigma2 (GUI).",
                            MessageBox.TYPE_INFO,
                        )
                        self._safe_update_status("Up to date", (0, 230, 118))
                    else:
                        self.session.open(
                            MessageBox,
                            "Update installation failed. Please check your internet connection.",
                            MessageBox.TYPE_ERROR,
                        )
                        self._safe_update_status("Update failed", (255, 50, 50))

                safe_call_from_thread(_done)

            threading.Thread(target=_run, daemon=True).start()

    def _on_update_finished(self, *args, **kwargs):
        from Screens.MessageBox import MessageBox
        self.session.open(
            MessageBox,
            f"{PLUGIN_NAME} update finished!\nPlease restart Enigma2 (GUI) to apply changes.",
            MessageBox.TYPE_INFO,
            timeout=10,
        )
        self._safe_update_status("Update completed", (0, 230, 118))

    def show_update_info(self):
        from Screens.MessageBox import MessageBox
        if hasattr(self, "update_info") and self.update_info:
            remote_ver = self.update_info.get("version", "")
            if remote_ver and is_newer_version(remote_ver, PLUGIN_VERSION):
                ch = self.update_info.get("changelog", "")
                msg = f"Update Available: v{remote_ver} (Current: v{PLUGIN_VERSION})\n\n"
                if ch:
                    msg += f"What's New:\n{ch}\n\n"
                msg += "Do you want to install this update now?"
                self.session.openWithCallback(
                    self._on_update_prompt_answer,
                    MessageBox,
                    msg,
                    MessageBox.TYPE_YESNO,
                )
                return

        info_text = (
            f"{PLUGIN_NAME} (v{PLUGIN_VERSION})\n\n"
            f"Status: Up to date\n"
            f"GitHub: https://github.com/popking159/lukaconnect"
        )
        self.session.open(MessageBox, info_text, MessageBox.TYPE_INFO, timeout=6)
