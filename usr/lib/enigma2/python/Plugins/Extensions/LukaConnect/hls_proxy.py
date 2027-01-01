# -*- coding: utf-8 -*-
"""
hls_proxy.py - Lightweight local HLS proxy for LukaConnect on Enigma2.
Rewrites master/media M3U8 playlists so that every sub-playlist and disguised
segment (.html -> .ts) is fetched with the required JWT ?token= and
Referer/Origin/User-Agent headers, and served with exact Content-Length
for rock-solid playback on eServiceHisilicon, GStreamer, and exteplayer3.
"""

import base64
import io
import queue
import re
import ssl
import threading
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import pycurl
except ImportError:
    pycurl = None

try:
    from .logger import log_debug, log_info, log_warn
except ImportError:
    try:
        from logger import log_debug, log_info, log_warn
    except ImportError:
        def log_debug(msg, *args):
            pass

        def log_info(msg, *args):
            pass

        def log_warn(msg, *args):
            pass

try:
    from .res_utils import audio_lang_matches
except ImportError:
    try:
        from res_utils import audio_lang_matches
    except ImportError:
        def audio_lang_matches(target_lang, lang_code="", name=""):
            t = str(target_lang or "").strip().lower()
            if not t or t == "auto":
                return False
            for raw in (lang_code, name):
                toks = [x for x in re.split(r"[^a-z0-9]+", str(raw or "").lower()) if x]
                if t in toks:
                    return True
            return False


try:
    from .vsembed_resolver import _DOH_CACHE, _mark_doh_ip_failed, _resolve_via_doh
except ImportError:
    try:
        from vsembed_resolver import _DOH_CACHE, _mark_doh_ip_failed, _resolve_via_doh
    except ImportError:
        _DOH_CACHE = {}

        def _mark_doh_ip_failed(host):
            pass

        def _resolve_via_doh(host, force_refresh=False):
            return None


def _b64u_encode(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _b64u_decode(b64_str):
    pad = "=" * (-len(b64_str) % 4)
    return base64.urlsafe_b64decode((b64_str + pad).encode("ascii")).decode("utf-8")


def _append_token(url, token):
    if not token:
        return url
    if "__TOKEN__" in url:
        return url.replace("__TOKEN__", token)
    if "token=" in url:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}token={token}"


def _make_ssl_ctx():
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    except Exception:
        return None


_SSL_CTX = _make_ssl_ctx()
_CURL_POOL = queue.LifoQueue(maxsize=8) if pycurl is not None else None
_STATICP_RE = re.compile(
    r"/staticp/([0-9a-f]{32})/[0-9a-f]{32}/[A-Za-z0-9_-]{22}-([0-9a-f]{1,10})\.jpg(?:$|\?|#)",
    re.IGNORECASE,
)


def _acquire_curl():
    if _CURL_POOL is not None:
        try:
            curl = _CURL_POOL.get_nowait()
            curl.reset()
            return curl
        except queue.Empty:
            pass
    return pycurl.Curl()


def _release_curl(curl):
    if curl is None:
        return
    if _CURL_POOL is not None:
        try:
            _CURL_POOL.put_nowait(curl)
            return
        except queue.Full:
            pass
    try:
        curl.close()
    except Exception:
        pass


def _is_ts_sync_at(data, off):
    if off < 0 or off >= len(data) or data[off] != 0x47:
        return False
    if off + 188 < len(data) and data[off + 188] != 0x47:
        return False
    if off + 376 < len(data) and data[off + 376] != 0x47:
        return False
    return True


def strip_disguised_segment_header(url, data):
    """
    Strips prepended photo/image headers (e.g. VidSrc /staticp/ JPEG+TS) so
    Enigma2 demuxers receive clean 188-byte-aligned MPEG-TS packets starting with 0x47.
    """
    if not data or data[0] == 0x47:
        return data

    # Fast exact offset calculation for /staticp/<ck>/<Q>/<code>-<hex>.jpg segments
    m = _STATICP_RE.search(str(url or ""))
    if m:
        try:
            pb = int(m.group(2), 16) - int(m.group(1)[:7], 16)
            if 0 < pb < len(data) and data[pb] == 0x47:
                return data[pb:]
        except Exception:
            pass

    # Generic JPEG-prepended MPEG-TS fallback (search for EOI 0xFF 0xD9 followed by 0x47 sync)
    if data[:2] == b"\xff\xd8":
        pos = data.find(b"\xff\xd9", 2)
        while pos != -1:
            off = pos + 2
            if _is_ts_sync_at(data, off):
                return data[off:]
            pos = data.find(b"\xff\xd9", pos + 2)

    # Generic PNG-prepended MPEG-TS fallback (search for IEND chunk + CRC followed by 0x47 sync)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        pos = data.find(b"IEND\xaeB\x60\x82", 8)
        if pos != -1:
            off = pos + 8
            if _is_ts_sync_at(data, off):
                return data[off:]

    return data


def _build_resolve_list(url):
    """Build pycurl RESOLVE entries from the shared DoH cache."""
    if not _DOH_CACHE:
        return []
    entries = []
    parsed = urllib.parse.urlparse(url)
    url_host = parsed.hostname
    url_port = parsed.port or (443 if parsed.scheme == "https" else 80)
    for host, ip in list(_DOH_CACHE.items()):
        if not host or not ip:
            continue
        ports = {80, 443}
        if host == url_host and url_port:
            ports.add(url_port)
        for p in ports:
            entries.append(f"{host}:{p}:{ip}")
    return entries


def _fetch_upstream(url, headers, timeout=20, _doh_retried=False):
    """
    Fetches upstream URL bytes using a pooled pycurl handle (reusing TLS/HTTP2
    connections across HTTPServer worker threads) with DoH RESOLVE override
    and urllib fallback.
    Returns (status_code, final_url, body_bytes).
    """
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname

    if pycurl is not None:
        curl = _acquire_curl()
        buf = io.BytesIO()
        curl.setopt(pycurl.URL, url)
        curl.setopt(pycurl.WRITEDATA, buf)
        curl.setopt(pycurl.TIMEOUT, timeout)
        curl.setopt(pycurl.CONNECTTIMEOUT, 5)
        curl.setopt(pycurl.FOLLOWLOCATION, 1)
        curl.setopt(pycurl.MAXREDIRS, 5)
        curl.setopt(pycurl.SSL_VERIFYPEER, 0)
        curl.setopt(pycurl.SSL_VERIFYHOST, 0)
        curl.setopt(pycurl.NOSIGNAL, 1)
        try:
            curl.setopt(pycurl.IPRESOLVE, pycurl.IPRESOLVE_V4)
        except Exception:
            pass
        try:
            resolve_list = _build_resolve_list(url)
            if resolve_list:
                curl.setopt(pycurl.RESOLVE, resolve_list)
        except Exception:
            pass
        if headers:
            curl.setopt(pycurl.HTTPHEADER, [f"{k}: {v}" for k, v in headers.items()])
        try:
            curl.perform()
        except pycurl.error:
            eff_url = ""
            try:
                eff_url = curl.getinfo(pycurl.EFFECTIVE_URL) or ""
            except Exception:
                pass
            try:
                curl.close()
            except Exception:
                pass
            if not _doh_retried:
                eff_host = urllib.parse.urlparse(eff_url).hostname if eff_url else None
                target_host = eff_host or host
                if target_host:
                    if target_host in _DOH_CACHE:
                        _mark_doh_ip_failed(target_host)
                    if _resolve_via_doh(target_host, force_refresh=True):
                        return _fetch_upstream(url, headers, timeout=timeout, _doh_retried=True)
            raise
        code = int(curl.getinfo(pycurl.RESPONSE_CODE) or 200)
        final_url = curl.getinfo(pycurl.EFFECTIVE_URL) or url
        _release_curl(curl)
        raw = buf.getvalue()
        if raw[:2] == b"\x1f\x8b":
            try:
                raw = zlib.decompress(raw, 16 + zlib.MAX_WBITS)
            except Exception:
                pass
        return code, final_url, raw

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, context=_SSL_CTX, timeout=timeout) as resp:
            code = resp.getcode() or 200
            final_url = resp.geturl() or url
            raw = resp.read()
            enc = resp.headers.get("Content-Encoding", "").lower()
            if enc == "gzip" or raw[:2] == b"\x1f\x8b":
                try:
                    raw = zlib.decompress(raw, 16 + zlib.MAX_WBITS)
                except Exception:
                    pass
            return code, final_url, raw
    except Exception:
        if not _doh_retried and host and host not in _DOH_CACHE and _resolve_via_doh(host):
            return _fetch_upstream(url, headers, timeout=timeout, _doh_retried=True)
        raise


def _build_prefetch_cache(prefetched_playlists):
    cache = {}
    if not isinstance(prefetched_playlists, dict):
        return cache
    for k, v in prefetched_playlists.items():
        if k and isinstance(v, str) and "#EXTM3U" in v:
            cache[k] = v
            if "_lcv=" not in k:
                base_k = k.split("?", 1)[0]
                if base_k and base_k not in cache:
                    cache[base_k] = v
    return cache


def _set_m3u8_attr(line, key, value):
    pat = re.compile(rf'\b{re.escape(key)}=(?:YES|NO|"[^"]*"|[^,\s]+)', re.IGNORECASE)
    if pat.search(line):
        return pat.sub(f"{key}={value}", line, count=1)
    return f"{line},{key}={value}"


def _apply_audio_preference(lines, audio_lang):
    """
    Promotes the user-preferred audio track to DEFAULT=YES,AUTOSELECT=YES (and first
    in its group) while demoting other tracks to DEFAULT=NO,AUTOSELECT=NO.
    """
    target = str(audio_lang or "en").strip().lower()
    audio_indices_by_group = {}
    audio_meta = {}

    for idx, ln in enumerate(lines):
        if ln.startswith("#EXT-X-MEDIA:") and re.search(r"\bTYPE=AUDIO\b", ln, re.IGNORECASE):
            m_grp = re.search(r'GROUP-ID="([^"]*)"', ln, re.IGNORECASE)
            m_lang = re.search(r'LANGUAGE="([^"]*)"', ln, re.IGNORECASE)
            m_name = re.search(r'NAME="([^"]*)"', ln, re.IGNORECASE)
            grp = m_grp.group(1) if m_grp else ""
            meta = {
                "idx": idx,
                "grp": grp,
                "lang": m_lang.group(1) if m_lang else "",
                "name": m_name.group(1) if m_name else "",
                "is_default": bool(re.search(r"\bDEFAULT=YES\b", ln, re.IGNORECASE)),
            }
            audio_meta[idx] = meta
            audio_indices_by_group.setdefault(grp, []).append(meta)

    if not audio_indices_by_group:
        return lines

    new_lines = list(lines)
    for grp, items in audio_indices_by_group.items():
        winner = None
        if target and target != "auto":
            for it in items:
                if audio_lang_matches(target, it["lang"], it["name"]):
                    winner = it
                    break
        if winner is None:
            for it in items:
                if it["is_default"]:
                    winner = it
                    break
        if winner is None and target != "en":
            for it in items:
                if audio_lang_matches("en", it["lang"], it["name"]):
                    winner = it
                    break
        if winner is None:
            winner = items[0]

        reordered_group = []
        win_line = _set_m3u8_attr(lines[winner["idx"]], "DEFAULT", "YES")
        win_line = _set_m3u8_attr(win_line, "AUTOSELECT", "YES")
        reordered_group.append(win_line)
        for it in items:
            if it["idx"] == winner["idx"]:
                continue
            other_line = _set_m3u8_attr(lines[it["idx"]], "DEFAULT", "NO")
            other_line = _set_m3u8_attr(other_line, "AUTOSELECT", "NO")
            reordered_group.append(other_line)

        for slot_pos, it in enumerate(items):
            new_lines[it["idx"]] = reordered_group[slot_pos]

    return new_lines


class _HLSProxyServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, handler_class, headers=None, token="", prefetched_playlists=None, audio_lang="en"):
        self.upstream_headers = dict(headers) if headers else {}
        self.playback_token = token or ""
        self.audio_lang = str(audio_lang or "en").strip().lower()
        self.prefetched_playlists = _build_prefetch_cache(prefetched_playlists)
        self._prefetch_lock = threading.Lock()
        super().__init__(server_address, handler_class)


class _HLSProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _build_upstream_headers(self, for_segment=False):
        hdrs = {
            "User-Agent": self.server.upstream_headers.get(
                "User-Agent",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            ),
            "Accept": "*/*",
            "Accept-Encoding": "identity" if for_segment else "gzip, deflate",
        }
        if pycurl is None:
            hdrs["Connection"] = "close"
        ref = self.server.upstream_headers.get("Referer")
        orig = self.server.upstream_headers.get("Origin")
        if ref:
            hdrs["Referer"] = ref
        if orig:
            hdrs["Origin"] = orig
        return hdrs

    def _rewrite_playlist(self, text, base_url):
        host_port = f"http://127.0.0.1:{self.server.server_address[1]}"
        is_master = "#EXT-X-STREAM-INF:" in text
        out_lines = []
        expect_stream_uri = False

        raw_lines = [raw.strip() for raw in text.splitlines() if raw.strip()]
        if is_master and "#EXT-X-MEDIA:" in text:
            raw_lines = _apply_audio_preference(raw_lines, getattr(self.server, "audio_lang", "en"))

        for line in raw_lines:
            if line.startswith("#"):
                if line.startswith("#EXT-X-STREAM-INF:"):
                    expect_stream_uri = True
                    out_lines.append(line)
                    continue

                if 'URI="' in line:
                    def _repl_uri(m):
                        rel = m.group(1)
                        abs_u = urllib.parse.urljoin(base_url, rel)
                        route = "playlist.m3u8" if (
                            "#EXT-X-MEDIA:" in line
                            or ".m3u8" in abs_u
                            or "/pl/" in abs_u
                            or "/plp/" in abs_u
                            or "/pla/" in abs_u
                        ) else "seg.ts"
                        return f'URI="{host_port}/{route}?u={_b64u_encode(abs_u)}"'

                    line = re.sub(r'URI="([^"]+)"', _repl_uri, line)

                out_lines.append(line)
                continue

            abs_url = urllib.parse.urljoin(base_url, line)
            if is_master or expect_stream_uri or ".m3u8" in abs_url.split("?")[0]:
                proxied = f"{host_port}/playlist.m3u8?u={_b64u_encode(abs_url)}"
                expect_stream_uri = False
            else:
                proxied = f"{host_port}/seg.ts?u={_b64u_encode(abs_url)}"
            out_lines.append(proxied)

        return ("\n".join(out_lines) + "\n").encode("utf-8")

    def do_HEAD(self):
        self._handle_request(head_only=True)

    def do_GET(self):
        self._handle_request(head_only=False)

    def _handle_request(self, head_only=False):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        u_param = qs.get("u", [""])[0]
        if not u_param:
            self.send_error(400, "Missing u parameter")
            return

        try:
            target_url = _b64u_decode(u_param)
        except Exception:
            self.send_error(400, "Invalid u parameter")
            return

        signed_url = _append_token(target_url, self.server.playback_token)

        if parsed.path.startswith("/playlist"):
            self._serve_playlist(signed_url, head_only=head_only)
        else:
            self._serve_segment(signed_url, head_only=head_only)

    def _serve_playlist(self, url, head_only=False):
        try:
            text = None
            final_url = url
            with self.server._prefetch_lock:
                prefetched = self.server.prefetched_playlists
                text = prefetched.get(url)
                if text is None and "_lcv=" not in url:
                    text = prefetched.get(url.split("?", 1)[0])

            if text is None:
                code, final_url, raw = _fetch_upstream(
                    url, self._build_upstream_headers(for_segment=False), timeout=15
                )
                if code >= 400:
                    log_warn("[HLSProxy] Upstream playlist HTTP %d for %s", code, url[:80])
                    self.send_error(code, f"Upstream HTTP {code}")
                    return

                text = raw.decode("utf-8", errors="ignore")

            body = self._rewrite_playlist(text, final_url)

            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            log_warn("[HLSProxy] Playlist error for %s: %s", url[:80], e)
            try:
                self.send_error(502, f"Upstream playlist error: {e}")
            except Exception:
                pass

    def _serve_segment(self, url, head_only=False):
        try:
            code, _final_url, data = _fetch_upstream(
                url, self._build_upstream_headers(for_segment=True), timeout=20
            )
            if code >= 400 or not data:
                log_warn("[HLSProxy] Upstream segment HTTP %d (len=%d) for %s", code, len(data), url[:80])
                self.send_error(code if code >= 400 else 502, "Upstream segment error")
                return

            data = strip_disguised_segment_header(url, data)
            if not data:
                self.send_error(502, "Empty segment after stripping")
                return

            total_len = len(data)
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                m = re.match(r"bytes=(\d*)-(\d*)", rng)
                if m:
                    start = int(m.group(1)) if m.group(1) else 0
                    end = int(m.group(2)) if m.group(2) else total_len - 1
                    end = min(end, total_len - 1)
                    if start <= end < total_len:
                        chunk = data[start:end + 1]
                        self.send_response(206)
                        self.send_header("Content-Type", "video/mp2t")
                        self.send_header("Content-Range", f"bytes {start}-{end}/{total_len}")
                        self.send_header("Content-Length", str(len(chunk)))
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        if not head_only:
                            self.wfile.write(chunk)
                        return

            # Always send exact Content-Length so eServiceHisilicon never gets -5 EOF
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Content-Length", str(total_len))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Connection", "close")
            self.end_headers()
            if not head_only:
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            log_warn("[HLSProxy] Segment error for %s: %s", url[:80], e)
            try:
                self.send_error(502, f"Upstream segment error: {e}")
            except Exception:
                pass


class LocalHLSProxy:
    """Manages a background 127.0.0.1 HTTP server that proxies and signs HLS streams."""

    def __init__(self, headers=None, token="", prefetched_playlists=None, audio_lang="en"):
        self.headers = dict(headers) if headers else {}
        self.token = token or ""
        self.audio_lang = str(audio_lang or "en").strip().lower()
        self.prefetched_playlists = dict(prefetched_playlists) if prefetched_playlists else {}
        self._server = None
        self._thread = None
        self.port = None

    def start(self):
        if self._server is not None:
            return self.port
        self._server = _HLSProxyServer(
            ("127.0.0.1", 0),
            _HLSProxyHandler,
            headers=self.headers,
            token=self.token,
            prefetched_playlists=self.prefetched_playlists,
            audio_lang=self.audio_lang,
        )
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="LukaConnectHLSProxy",
            daemon=True,
        )
        self._thread.start()
        log_info("[HLSProxy] Started local HLS proxy on 127.0.0.1:%d", self.port)
        return self.port

    def update(self, headers=None, token=None, prefetched_playlists=None, audio_lang=None):
        if headers is not None:
            self.headers = dict(headers)
            if self._server is not None:
                self._server.upstream_headers = self.headers
        if token is not None:
            self.token = token
            if self._server is not None:
                self._server.playback_token = self.token
        if audio_lang is not None:
            self.audio_lang = str(audio_lang).strip().lower()
            if self._server is not None:
                self._server.audio_lang = self.audio_lang
        if prefetched_playlists is not None:
            self.prefetched_playlists = dict(prefetched_playlists)
            if self._server is not None:
                with self._server._prefetch_lock:
                    self._server.prefetched_playlists = _build_prefetch_cache(self.prefetched_playlists)

    def get_playlist_url(self, upstream_url):
        if self._server is None:
            self.start()
        return f"http://127.0.0.1:{self.port}/playlist.m3u8?u={_b64u_encode(upstream_url)}"

    def stop(self):
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
                log_debug("[HLSProxy] Stopped local HLS proxy on port %s", self.port)
            except Exception:
                pass
            self._server = None
            self._thread = None
            self.port = None
