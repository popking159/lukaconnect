# -*- coding: utf-8 -*-
"""
download_manager.py - Background Download Manager & Screen for LukaConnect (matching LukaTV).
Supports both HLS (.m3u8 / /pl/ with JWT token + DoH via hls_proxy._fetch_upstream)
and direct HTTP media streams, with Start/Resume, Pause, Stop, Delete, and JSON persistence.
"""

import json
import os
import re
import threading
import urllib.parse

from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.MenuList import MenuList
from enigma import (  # type: ignore
    RT_HALIGN_LEFT,
    RT_HALIGN_RIGHT,
    RT_VALIGN_CENTER,
    eListboxPythonMultiContent,
    eTimer,
    gFont,
)
from Screens.Screen import Screen

try:
    from .hls_proxy import _append_token, _fetch_upstream, strip_disguised_segment_header
except ImportError:
    from hls_proxy import _append_token, _fetch_upstream, strip_disguised_segment_header
from .logger import log_info, log_warn
from .res_utils import PLUGIN_VERSION, get_adapted_skin, get_theme_hex, scale_coord

JOBS_DIR = "/etc/enigma2/lukaconnect" if os.name != "nt" else os.path.join(
    os.environ.get("TEMP", "C:\\tmp"), "lukaconnect"
)
JOBS_FILE = os.path.join(JOBS_DIR, "downloads.json")


def _theme_hex_int():
    try:
        return int(get_theme_hex().lstrip("#"), 16)
    except Exception:
        return 0x00E5FF


def _sanitize_filename(title, ext=".ts"):
    clean = re.sub(r'[\\/:*?"<>|]+', "_", str(title or "LukaConnect_Video")).strip()
    clean = re.sub(r"\s+", "_", clean)[:90] or "LukaConnect_Video"
    if not clean.lower().endswith(ext):
        clean += ext
    return clean


def _get_download_dir():
    try:
        from Components.config import config
        val = config.plugins.LukaConnect.download_location.value
        if val:
            return val
    except Exception:
        pass
    if os.name == "nt":
        return os.path.join(os.environ.get("TEMP", "C:\\tmp"), "lukaconnect_downloads")
    for candidate in ("/media/hdd/movie", "/media/usb/movie", "/tmp"):
        if os.path.isdir(candidate):
            return candidate
    return "/media/hdd/movie"


def build_download_entry(job):
    pct = job.get_percent()
    dl_mb = job.downloaded / 1048576.0
    if job.total_segments > 0:
        if job.status == "Downloading":
            status_text = f"{dl_mb:.1f} MB ({job.done_segments}/{job.total_segments} segs, {pct}%)"
        else:
            status_text = f"[{job.status}] {dl_mb:.1f} MB ({pct}%)"
    elif job.total > 0:
        tot_mb = job.total / 1048576.0
        if job.status == "Downloading":
            status_text = f"{dl_mb:.1f} MB / {tot_mb:.1f} MB ({pct}%)"
        else:
            status_text = f"[{job.status}] {dl_mb:.1f} MB / {tot_mb:.1f} MB"
    else:
        status_text = f"[{job.status}] {dl_mb:.1f} MB"

    res = [{"job": job}]
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(20), scale_coord(12), scale_coord(1160), scale_coord(42),
        0, RT_HALIGN_LEFT | RT_VALIGN_CENTER, job.title, 0xFFFFFF, 0xFFFFFF
    ))
    res.append((
        eListboxPythonMultiContent.TYPE_TEXT,
        scale_coord(1190), scale_coord(12), scale_coord(550), scale_coord(42),
        0, RT_HALIGN_RIGHT | RT_VALIGN_CENTER, status_text, 0xFFD700, 0xFFFFFF
    ))

    theme_color = _theme_hex_int()
    res.append((
        eListboxPythonMultiContent.TYPE_PROGRESS,
        scale_coord(20), scale_coord(70), scale_coord(1720), scale_coord(24),
        pct, 1, theme_color, theme_color, 0x222632, 0x222632
    ))
    return res


class LukaConnectDownloadJob:
    def __init__(self, url, dest_path, title, headers=None, token=""):
        self.url = url
        self.dest_path = dest_path
        self.title = title
        self.headers = dict(headers) if headers else {}
        self.token = token or ""
        self.status = "Queued"
        self.downloaded = 0
        self.total = 0
        self.done_segments = 0
        self.total_segments = 0
        self._segment_urls = []
        self.stop_event = threading.Event()
        self.thread = None

    def get_percent(self):
        if self.status == "Completed":
            return 100
        if self.total_segments > 0:
            return min(100, int((self.done_segments * 100) / self.total_segments))
        if self.total > 0:
            return min(100, int((self.downloaded * 100) / self.total))
        return 0

    def start(self):
        if self.status in ("Downloading", "Completed"):
            return
        self.stop_event.clear()
        self.status = "Downloading"
        self.thread = threading.Thread(target=self._download_worker, daemon=True)
        self.thread.start()

    def pause(self):
        if self.status == "Downloading":
            self.status = "Paused"
            self.stop_event.set()

    def stop(self):
        self.status = "Stopped"
        self.stop_event.set()

    def _build_headers(self):
        hdrs = {
            "User-Agent": self.headers.get(
                "User-Agent",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
            ),
            "Accept": "*/*",
        }
        if self.headers.get("Referer"):
            hdrs["Referer"] = self.headers["Referer"]
        if self.headers.get("Origin"):
            hdrs["Origin"] = self.headers["Origin"]
        return hdrs

    def _extract_media_segments(self, playlist_url, hdrs):
        """Resolves master or media M3U8 into an ordered list of signed segment URLs."""
        signed = _append_token(playlist_url, self.token)
        code, final_url, raw = _fetch_upstream(signed, hdrs, timeout=15)
        if code >= 400 or not raw:
            raise RuntimeError(f"HTTP {code}")
        text = raw.decode("utf-8", errors="ignore")
        if "#EXTM3U" not in text:
            return None, raw

        # If master playlist, select highest bandwidth variant
        if "#EXT-X-STREAM-INF:" in text:
            best_bw = -1
            best_uri = None
            cur_bw = 0
            expect_uri = False
            for line in text.splitlines():
                ln = line.strip()
                if not ln:
                    continue
                if ln.startswith("#EXT-X-STREAM-INF:"):
                    m_bw = re.search(r"BANDWIDTH=(\d+)", ln)
                    cur_bw = int(m_bw.group(1)) if m_bw else 0
                    expect_uri = True
                elif expect_uri and not ln.startswith("#"):
                    if cur_bw >= best_bw:
                        best_bw = cur_bw
                        best_uri = urllib.parse.urljoin(final_url, ln)
                    expect_uri = False
            if best_uri:
                return self._extract_media_segments(best_uri, hdrs)

        segs = []
        for line in text.splitlines():
            ln = line.strip()
            if not ln or ln.startswith("#"):
                continue
            segs.append(_append_token(urllib.parse.urljoin(final_url, ln), self.token))
        return segs, None

    def _download_worker(self):
        try:
            os.makedirs(os.path.dirname(self.dest_path), exist_ok=True)
            hdrs = self._build_headers()

            if not self._segment_urls:
                segs, direct_raw = self._extract_media_segments(self.url, hdrs)
                if segs is None:
                    # Direct non-HLS file
                    with open(self.dest_path, "wb") as f:
                        f.write(direct_raw or b"")
                    self.downloaded = len(direct_raw or b"")
                    self.total = self.downloaded
                    self.status = "Completed"
                    return
                self._segment_urls = segs
                self.total_segments = len(segs)

            if not self._segment_urls:
                self.status = "Error: No segments"
                return

            mode = "ab" if (self.done_segments > 0 and os.path.exists(self.dest_path)) else "wb"
            if mode == "wb":
                self.downloaded = 0
                self.done_segments = 0

            with open(self.dest_path, mode) as out_f:
                for idx in range(self.done_segments, self.total_segments):
                    if self.stop_event.is_set():
                        return
                    seg_url = self._segment_urls[idx]
                    code, _furl, chunk = _fetch_upstream(seg_url, hdrs, timeout=20)
                    if code >= 400 or not chunk:
                        # Retry segment once before failing
                        code, _furl, chunk = _fetch_upstream(seg_url, hdrs, timeout=20)
                    if code >= 400 or not chunk:
                        self.status = f"Error: Seg {idx + 1} HTTP {code}"
                        return
                    chunk = strip_disguised_segment_header(seg_url, chunk)
                    out_f.write(chunk)
                    self.downloaded += len(chunk)
                    self.done_segments = idx + 1

            if not self.stop_event.is_set():
                self.status = "Completed"
                log_info("[Download] Completed: %s -> %s (%.1f MB)", self.title, self.dest_path, self.downloaded / 1048576.0)
        except Exception as e:
            log_warn("[Download] Error downloading %s: %s", self.title, e)
            self.status = f"Error: {str(e)[:28]}"


class DownloadEngine:
    jobs = []
    _loaded = False

    @classmethod
    def load_jobs(cls):
        if cls._loaded:
            return
        cls._loaded = True
        if not os.path.exists(JOBS_FILE):
            return
        try:
            with open(JOBS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                for entry in data:
                    if not isinstance(entry, dict) or not entry.get("url"):
                        continue
                    dest = entry.get("dest_path") or os.path.join(
                        _get_download_dir(),
                        _sanitize_filename(entry.get("title", "Video")),
                    )
                    job = LukaConnectDownloadJob(
                        entry["url"],
                        dest,
                        entry.get("title", "Video"),
                        headers=entry.get("headers"),
                        token=entry.get("token", ""),
                    )
                    if os.path.exists(dest):
                        job.downloaded = os.path.getsize(dest)
                    job.status = entry.get("status", "Queued")
                    if job.status == "Downloading":
                        job.status = "Paused"
                    cls.jobs.append(job)
        except Exception as e:
            log_warn("[Download] Failed loading jobs: %s", e)

    @classmethod
    def save_jobs(cls):
        try:
            os.makedirs(JOBS_DIR, exist_ok=True)
            payload = [
                {
                    "url": j.url,
                    "dest_path": j.dest_path,
                    "title": j.title,
                    "headers": j.headers,
                    "token": j.token,
                    "status": j.status,
                }
                for j in cls.jobs
            ]
            with open(JOBS_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as e:
            log_warn("[Download] Failed saving jobs: %s", e)

    @classmethod
    def add_job(cls, url, title, headers=None, token="", auto_start=True):
        cls.load_jobs()
        dest_dir = _get_download_dir()
        try:
            os.makedirs(dest_dir, exist_ok=True)
        except Exception:
            pass
        filename = _sanitize_filename(title, ext=".ts")
        dest_path = os.path.join(dest_dir, filename)
        job = LukaConnectDownloadJob(url, dest_path, title, headers=headers, token=token)
        cls.jobs.insert(0, job)
        cls.save_jobs()
        if auto_start:
            job.start()
        return job

    @classmethod
    def remove_job(cls, job):
        if job in cls.jobs:
            cls.jobs.remove(job)
            cls.save_jobs()


class LukaConnectDownloadManagerScreen(Screen):
    """Download Manager screen matching LukaTV style with live progress bars."""
    skin = """
    <screen name="LukaConnectDownloadManagerScreen" position="0,0" size="1920,1080" backgroundColor="#10121A" flags="wfNoBorder">
        <!-- Header Bar -->
        <eLabel position="40,30" size="1840,75" backgroundColor="#181D26" cornerRadius="16" zPosition="-1" />
        <widget name="header_title" position="70,48" size="680,40" font="Regular;32" foregroundColor="{theme_hex}" transparent="1" noWrap="1" zPosition="2" />
        <widget name="header_save_dir" position="760,50" size="880,36" font="Regular;22" foregroundColor="#CCCCCC" halign="right" valign="center" transparent="1" noWrap="1" zPosition="2" />
        <widget name="header_version" position="1660,48" size="180,40" font="Regular;26" foregroundColor="#888888" halign="right" valign="center" transparent="1" zPosition="2" />

        <!-- Downloads List Card (6 items x 120 = 720) -->
        <eLabel position="40,125" size="1840,765" backgroundColor="#151722" cornerRadius="20" zPosition="-1" />
        <widget name="list" position="75,150" size="1770,720" selectionPixmap="{sel_1770_120}" {scrollbar_attrs} transparent="1" zPosition="2" />

        <!-- Status Hint -->
        <widget name="info" position="75,912" size="1770,38" font="Regular;24" foregroundColor="#CCCCCC" halign="center" transparent="1" zPosition="2" />

        <!-- Bottom 3D Action Pill Buttons -->
        <eLabel position="160,980" size="280,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="160,1026" size="280,6" backgroundColor="#E53935" cornerRadius="3" zPosition="2" />
        <widget name="key_red" position="160,980" size="280,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="570,980" size="280,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="570,1026" size="280,6" backgroundColor="#43A047" cornerRadius="3" zPosition="2" />
        <widget name="key_green" position="570,980" size="280,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="980,980" size="280,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="980,1026" size="280,6" backgroundColor="#FDD835" cornerRadius="3" zPosition="2" />
        <widget name="key_yellow" position="980,980" size="280,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />

        <eLabel position="1390,980" size="280,52" backgroundColor="#1A222C" cornerRadius="8" zPosition="1" />
        <eLabel position="1390,1026" size="280,6" backgroundColor="#1E88E5" cornerRadius="3" zPosition="2" />
        <widget name="key_blue" position="1390,980" size="280,44" font="Regular;24" halign="center" valign="center" foregroundColor="#FFFFFF" transparent="1" zPosition="3" />
    </screen>
    """

    def __init__(self, session):
        Screen.__init__(self, session)
        self.session = session
        self.skin = get_adapted_skin(self.skin)

        DownloadEngine.load_jobs()

        self["header_title"] = Label("LukaConnect — Download Manager")
        self["header_save_dir"] = Label(f"Save dir: {_get_download_dir()}")
        self["header_version"] = Label(f"v{PLUGIN_VERSION}")
        self["info"] = Label("GREEN: Start/Resume   |   YELLOW: Pause   |   BLUE: Stop   |   RED: Delete   |   EXIT: Back")

        self["key_red"] = Label("Delete")
        self["key_green"] = Label("Start / Resume")
        self["key_yellow"] = Label("Pause")
        self["key_blue"] = Label("Stop")

        self["list"] = MenuList([], enableWrapAround=True, content=eListboxPythonMultiContent)
        self["list"].l.setFont(0, gFont("Regular", scale_coord(28)))
        self["list"].l.setItemHeight(scale_coord(120))

        self["actions"] = ActionMap(["ColorActions", "OkCancelActions"], {
            "cancel": self.close_manager,
            "red": self.delete_job,
            "green": self.resume_job,
            "yellow": self.pause_job,
            "blue": self.stop_job,
        }, -1)

        self.refresh_timer = eTimer()
        self.refresh_timer.callback.append(self.update_list)
        self.refresh_timer.start(1000, False)
        self.onClose.append(self._cleanup)
        self.update_list()

    def _cleanup(self):
        self.refresh_timer.stop()
        DownloadEngine.save_jobs()

    def close_manager(self):
        self.close()

    def update_list(self):
        cur_idx = 0
        try:
            cur_idx = self["list"].getSelectedIndex()
        except Exception:
            pass
        list_data = [build_download_entry(job) for job in DownloadEngine.jobs]
        self["list"].setList(list_data)
        if list_data and cur_idx < len(list_data):
            try:
                self["list"].moveToIndex(cur_idx)
            except Exception:
                pass

    def pause_job(self):
        sel = self["list"].getCurrent()
        if sel:
            sel[0]["job"].pause()
            self.update_list()

    def resume_job(self):
        sel = self["list"].getCurrent()
        if sel:
            sel[0]["job"].start()
            self.update_list()

    def stop_job(self):
        sel = self["list"].getCurrent()
        if sel:
            sel[0]["job"].stop()
            self.update_list()

    def delete_job(self):
        sel = self["list"].getCurrent()
        if sel:
            job = sel[0]["job"]
            job.stop()
            try:
                if job.dest_path and os.path.exists(job.dest_path) and job.status != "Completed":
                    os.remove(job.dest_path)
            except Exception:
                pass
            DownloadEngine.remove_job(job)
            self.update_list()
