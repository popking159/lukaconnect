# -*- coding: utf-8 -*-
"""
vsembed_resolver.py - Dedicated Stream Resolver for LukaConnect.
Combines system urlparser (parserVIDSRC) integration with a dedicated pure-Python
ChaCha20/WASM engine, pycurl/IPv4-safe networking, generate.php token acquisition,
and subtitle discovery.
"""

import os
import re
import ssl
import json
import queue
import zlib
import time
import base64
import struct
import socket
import hashlib
import threading
import urllib.request
import urllib.parse
import http.cookiejar
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import pycurl
except ImportError:
    pycurl = None

try:
    from .logger import log_info, log_warn, log_error, log_exception
except ImportError:
    try:
        from logger import log_info, log_warn, log_error, log_exception
    except ImportError:
        import sys
        sys.path.append(os.path.dirname(__file__))
        from logger import log_info, log_warn, log_error, log_exception

try:
    from .res_utils import audio_lang_matches, get_audio_lang
except ImportError:
    try:
        from res_utils import audio_lang_matches, get_audio_lang
    except ImportError:
        def get_audio_lang():
            return "en"

        def audio_lang_matches(target_lang, lang_code="", name=""):
            t = str(target_lang or "").strip().lower()
            if not t or t == "auto":
                return False
            for raw in (lang_code, name):
                toks = [x for x in re.split(r"[^a-z0-9]+", str(raw or "").lower()) if x]
                if t in toks:
                    return True
            return False


# Prefer IPv4 (AF_INET) to prevent [Errno 101] Network is unreachable on Linux STBs,
# with automatic DNS-over-HTTPS (DoH) cache override if ISP DNS blocks a domain.
_orig_getaddrinfo = socket.getaddrinfo
_DOH_CACHE = {}       # hostname -> ipv4_str
_DOH_FAILED_IPS = set()  # set of (hostname, ipv4_str) that timed out/failed


def _is_ip_literal(host):
    if not host:
        return True
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return ":" in str(host)


def _tcp_probe_ip(ip, port=443, timeout=2.5):
    """Quickly checks whether an IPv4 address accepts a TCP connection."""
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((ip, port))
        return True
    except Exception:
        return False
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def _mark_doh_ip_failed(host):
    """Marks the currently cached DoH IP for host as unreachable so next lookup rotates."""
    if not host:
        return
    bad_ip = _DOH_CACHE.pop(host, None)
    if bad_ip:
        _DOH_FAILED_IPS.add((host, bad_ip))
        log_warn("[LukaConnect] [DoH] Marked unreachable IP %s -> %s", host, bad_ip)


def _resolve_via_doh(host, force_refresh=False):
    """
    Resolves A records via Cloudflare (1.1.1.1) and Google (8.8.8.8) DoH,
    skipping previously failed IPs and TCP-probing candidates on port 443
    so blocked anycast IPs (e.g. 188.114.97.6) are bypassed immediately.
    """
    if not host or _is_ip_literal(host):
        return None
    if not force_refresh and host in _DOH_CACHE:
        return _DOH_CACHE[host]
    ctx = None
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    except Exception:
        pass
    doh_urls = [
        (f"https://1.1.1.1/dns-query?name={urllib.parse.quote(host)}&type=A", {"Accept": "application/dns-json"}),
        (f"https://8.8.8.8/resolve?name={urllib.parse.quote(host)}&type=A", {"Accept": "application/json"}),
    ]
    candidates = []
    seen = set()
    for durl, dhdr in doh_urls:
        try:
            req = urllib.request.Request(durl, headers=dhdr)
            with urllib.request.urlopen(req, context=ctx, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore"))
                for ans in data.get("Answer", []):
                    if ans.get("type") == 1 and ans.get("data"):
                        ip = str(ans["data"]).strip()
                        if ip and ip not in seen and (host, ip) not in _DOH_FAILED_IPS:
                            seen.add(ip)
                            candidates.append((ip, durl.split("/")[2]))
        except Exception:
            continue

    # Probe candidates to pick a reachable IP immediately
    for ip, provider in candidates:
        if _tcp_probe_ip(ip, 443, timeout=2.5):
            _DOH_CACHE[host] = ip
            log_info("[LukaConnect] [DoH] Resolved %s -> %s via %s (reachable)", host, ip, provider)
            return ip
        _DOH_FAILED_IPS.add((host, ip))
        log_warn("[LukaConnect] [DoH] Candidate %s -> %s via %s timed out on probe, skipping", host, ip, provider)

    # Fallback if all probes failed
    if candidates:
        ip, provider = candidates[0]
        _DOH_CACHE[host] = ip
        log_info("[LukaConnect] [DoH] Resolved %s -> %s via %s (fallback)", host, ip, provider)
        return ip
    return None


def _ipv4_first_getaddrinfo(host, port, *args, **kwargs):
    if isinstance(host, str) and host in _DOH_CACHE:
        ip = _DOH_CACHE[host]
        socktype = kwargs.get("type", args[1] if len(args) > 1 else socket.SOCK_STREAM)
        proto = kwargs.get("proto", args[2] if len(args) > 2 else 0)
        return [(socket.AF_INET, socktype or socket.SOCK_STREAM, proto, "", (ip, int(port)))]

    family = kwargs.get("family", args[0] if len(args) > 0 else 0)
    if family in (0, socket.AF_UNSPEC):
        try:
            new_args = list(args)
            if len(new_args) > 0:
                new_args[0] = socket.AF_INET
            kwargs_v4 = dict(kwargs)
            if "family" in kwargs_v4:
                kwargs_v4["family"] = socket.AF_INET
            v4 = _orig_getaddrinfo(host, port, *new_args, **kwargs_v4)
            if v4:
                return v4
        except Exception:
            pass
    try:
        return _orig_getaddrinfo(host, port, *args, **kwargs)
    except OSError:
        if isinstance(host, str) and not _is_ip_literal(host):
            ip = _resolve_via_doh(host)
            if ip:
                socktype = kwargs.get("type", args[1] if len(args) > 1 else socket.SOCK_STREAM)
                proto = kwargs.get("proto", args[2] if len(args) > 2 else 0)
                return [(socket.AF_INET, socktype or socket.SOCK_STREAM, proto, "", (ip, int(port)))]
        raise


socket.getaddrinfo = _ipv4_first_getaddrinfo

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class strwithmeta(str):
    """String wrapper holding associated metadata dictionary (e.g. HTTP headers)."""
    def __new__(cls, init_str, meta=None):
        instance = super(strwithmeta, cls).__new__(cls, init_str)
        instance.meta = dict(meta) if meta else {}
        return instance


def decorateUrl(url, metaParams=None):
    if metaParams is None:
        metaParams = {}
    return strwithmeta(url, metaParams)


def leb(b, p, signed=False):
    """Decodes a LEB128 integer from byte sequence b starting at index p."""
    r = s = 0
    while True:
        x = b[p]
        p += 1
        r |= (x & 0x7F) << s
        s += 7
        if not (x & 0x80):
            break
    if signed and (x & 0x40):
        r -= 1 << s
    return r, p


def wasmDecrypt(wasm, encB64):
    """
    Pure Python ChaCha20 decryptor for WebAssembly binary envelopes.
    Extracts XOR keys from wasm data section 11 and code section 10,
    then executes 20-round ChaCha20 quarter-rounds.
    """
    wasm = bytearray(wasm)
    if wasm[:4] != bytearray(b"\x00asm"):
        return ""
    secs = {}
    p = 8
    while p < len(wasm):
        sid = wasm[p]
        sz, p = leb(wasm, p + 1)
        secs.setdefault(sid, []).append(wasm[p:p + sz])
        p += sz
    if 10 not in secs or 11 not in secs:
        return ""
    mem = bytearray(65536)
    data = secs[11][0]
    n, p = leb(data, 0)
    for _seg in range(n):
        flag, p = leb(data, p)
        if flag != 0 or data[p] != 0x41:
            return ""
        off, p = leb(data, p + 1, True)
        sz, p = leb(data, p + 1)
        mem[off:off + sz] = data[p:p + sz]
        p += sz
    code = secs[10][0]
    n, p = leb(code, 0)
    body = bytearray()
    for _fn in range(n):
        sz, p = leb(code, p)
        if sz > len(body):
            body = code[p:p + sz]
        p += sz
    body = bytes(body)
    pairs = re.findall(
        b"\\x41([\\x00-\\x7f]|[\\x80-\\xff]+[\\x00-\\x7f])\\x28\\x02\\x00\\x41([\\x00-\\x7f]|[\\x80-\\xff]+[\\x00-\\x7f])\\x28\\x02\\x00\\x73",
        body
    )
    if len(pairs) < 8:
        return ""
    key = []
    for a, b in pairs[:8]:
        a = leb(bytearray(a), 0, True)[0]
        b = leb(bytearray(b), 0, True)[0]
        key.append(struct.unpack("<I", bytes(mem[a:a + 4]))[0] ^ struct.unpack("<I", bytes(mem[b:b + 4]))[0])
    rounds = body.count(b"\x77") // 16
    if rounds not in (8, 12, 20):
        rounds = 20
    enc = bytearray(base64.b64decode(encB64))
    if len(enc) < 13:
        return ""
    nonce = list(struct.unpack("<3I", bytes(enc[:12])))
    enc = enc[12:]
    M = 0xFFFFFFFF

    def qr(x, a, b, c, d):
        x[a] = (x[a] + x[b]) & M
        v = x[d] ^ x[a]
        x[d] = ((v << 16) & M) | (v >> 16)
        x[c] = (x[c] + x[d]) & M
        v = x[b] ^ x[c]
        x[b] = ((v << 12) & M) | (v >> 20)
        x[a] = (x[a] + x[b]) & M
        v = x[d] ^ x[a]
        x[d] = ((v << 8) & M) | (v >> 24)
        x[c] = (x[c] + x[d]) & M
        v = x[b] ^ x[c]
        x[b] = ((v << 7) & M) | (v >> 25)

    out = bytearray()
    for ctr, i in enumerate(range(0, len(enc), 64)):
        st = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574] + key + [ctr] + nonce
        x = list(st)
        for _round in range(rounds // 2):
            qr(x, 0, 4, 8, 12)
            qr(x, 1, 5, 9, 13)
            qr(x, 2, 6, 10, 14)
            qr(x, 3, 7, 11, 15)
            qr(x, 0, 5, 10, 15)
            qr(x, 1, 6, 11, 12)
            qr(x, 2, 7, 8, 13)
            qr(x, 3, 4, 9, 14)
        ks = bytearray(struct.pack("<16I", *[(x[k] + st[k]) & M for k in range(16)]))
        blk = enc[i:i + 64]
        out.extend(bytearray([blk[k] ^ ks[k] for k in range(len(blk))]))
    return out.decode("utf-8", "ignore")


class DedicatedHttpClient:
    """
    Dedicated HTTP Client with persistent pycurl handle reuse (keep-alive / HTTP2 /
    TLS session resumption across hops), gzip/deflate support, and disabled SSL verification.
    """
    def __init__(self):
        self.cookie_jar = http.cookiejar.CookieJar()
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        except Exception:
            ctx = None

        handlers = [urllib.request.HTTPCookieProcessor(self.cookie_jar)]
        if ctx:
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        self.opener = urllib.request.build_opener(*handlers)
        self.meta = {}
        self._curl = None

    def close(self):
        c = getattr(self, "_curl", None)
        if c is not None:
            self._curl = None
            try:
                c.close()
            except Exception:
                pass

    def __del__(self):
        self.close()

    def get_default_header(self):
        hdrs = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Sec-Ch-Ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
        }
        if pycurl is None:
            hdrs["Connection"] = "close"
        return hdrs

    def _get_page_pycurl(self, url, headers, post_data=None, timeout=12, return_data=True, connect_timeout=None):
        import io
        buf = io.BytesIO()
        c = self._curl
        if c is None:
            c = pycurl.Curl()
            self._curl = c
        else:
            c.reset()
        c.setopt(pycurl.URL, url)
        c.setopt(pycurl.WRITEDATA, buf)
        c.setopt(pycurl.TIMEOUT, timeout)
        c.setopt(pycurl.CONNECTTIMEOUT, connect_timeout if connect_timeout is not None else min(timeout, 4))
        c.setopt(pycurl.FOLLOWLOCATION, 1)
        c.setopt(pycurl.MAXREDIRS, 5)
        c.setopt(pycurl.SSL_VERIFYPEER, 0)
        c.setopt(pycurl.SSL_VERIFYHOST, 0)
        c.setopt(pycurl.NOSIGNAL, 1)
        try:
            c.setopt(pycurl.ACCEPT_ENCODING, "gzip, deflate")
        except Exception:
            pass
        try:
            c.setopt(pycurl.IPRESOLVE, pycurl.IPRESOLVE_V4)
        except Exception:
            pass
        # Apply DoH IP pin if cached for this host
        try:
            if _DOH_CACHE:
                parsed = urllib.parse.urlparse(url)
                url_host = parsed.hostname
                url_port = parsed.port or (443 if parsed.scheme == "https" else 80)
                resolve_entries = []
                for h, ip in list(_DOH_CACHE.items()):
                    ports = {80, 443}
                    if h == url_host and url_port:
                        ports.add(url_port)
                    for p in ports:
                        resolve_entries.append(f"{h}:{p}:{ip}")
                if resolve_entries:
                    c.setopt(pycurl.RESOLVE, resolve_entries)
        except Exception:
            pass
        if headers:
            hdr_list = [f"{k}: {v}" for k, v in headers.items()]
            c.setopt(pycurl.HTTPHEADER, hdr_list)
        if post_data:
            c.setopt(pycurl.POST, 1)
            c.setopt(pycurl.POSTFIELDS, post_data if isinstance(post_data, str) else urllib.parse.urlencode(post_data))
        try:
            c.perform()
            code = c.getinfo(pycurl.RESPONSE_CODE)
            final_url = c.getinfo(pycurl.EFFECTIVE_URL)
            self.meta["url"] = final_url
            self.meta["status_code"] = code
            raw = buf.getvalue()
            if raw[:2] == b"\x1f\x8b":
                try:
                    raw = zlib.decompress(raw, 16 + zlib.MAX_WBITS)
                except Exception:
                    pass
            ok = 200 <= int(code or 0) < 400
            if not ok:
                self.meta["error"] = f"HTTP {code}"
            if return_data:
                return ok, raw.decode("utf-8", "ignore")
            else:
                return ok, raw
        except Exception as e:
            connected = False
            try:
                is_https = str(url or "").lower().startswith("https://")
                t_val = c.getinfo(pycurl.APPCONNECT_TIME) if is_https else c.getinfo(pycurl.CONNECT_TIME)
                connected = bool(t_val and t_val > 0)
            except Exception:
                pass
            self.close()
            self.meta["error"] = str(e)
            self.meta["connected"] = connected
            return False, "" if return_data else b""

    def get_page(self, url, params=None, post_data=None, _doh_retried=False):
        if params is None:
            params = {}
        headers = dict(self.get_default_header())
        if "header" in params and isinstance(params["header"], dict):
            headers.update(params["header"])

        timeout = params.get("timeout", 12)
        connect_timeout = params.get("connect_timeout")
        return_data = params.get("return_data", True)
        self.meta = {"url": url, "status_code": None, "connected": False}

        # Priority 1: pycurl if available
        if pycurl is not None:
            try:
                ok, res = self._get_page_pycurl(
                    url,
                    headers,
                    post_data=post_data,
                    timeout=timeout,
                    return_data=return_data,
                    connect_timeout=connect_timeout,
                )
                if ok or self.meta.get("status_code"):
                    return ok, res
            except Exception:
                pass
            # Post-connect HTTP read timeout: server already accepted TCP/TLS, DoH rotation won't help
            if self.meta.get("connected"):
                return False, "" if return_data else b""
            # True DNS/connect failure: rotate DoH once and retry
            if not _doh_retried:
                host = urllib.parse.urlparse(url).hostname
                if host:
                    if host in _DOH_CACHE:
                        _mark_doh_ip_failed(host)
                    if _resolve_via_doh(host, force_refresh=True):
                        return self.get_page(url, params=params, post_data=post_data, _doh_retried=True)
            return False, "" if return_data else b""

        data = None
        if post_data:
            if isinstance(post_data, dict):
                data = urllib.parse.urlencode(post_data).encode("utf-8")
            elif isinstance(post_data, str):
                data = post_data.encode("utf-8")
            else:
                data = post_data

        req = urllib.request.Request(url, data=data, headers=headers)
        self.meta = {"url": url, "status_code": None}

        try:
            with self.opener.open(req, timeout=timeout) as resp:
                self.meta["url"] = resp.geturl()
                self.meta["status_code"] = resp.getcode()
                raw = resp.read()

                enc = resp.headers.get("Content-Encoding", "").lower()
                if enc == "gzip" or raw[:2] == b"\x1f\x8b":
                    try:
                        raw = zlib.decompress(raw, 16 + zlib.MAX_WBITS)
                    except Exception:
                        pass
                elif enc == "deflate":
                    try:
                        raw = zlib.decompress(raw)
                    except Exception:
                        pass

                if return_data:
                    return True, raw.decode("utf-8", "ignore")
                else:
                    return True, raw
        except urllib.error.HTTPError as e:
            self.meta["error"] = f"HTTP {e.code}: {e.reason}"
            self.meta["status_code"] = e.code
            try:
                err_body = e.read()
                if err_body[:2] == b"\x1f\x8b":
                    err_body = zlib.decompress(err_body, 16 + zlib.MAX_WBITS)
                if return_data:
                    return False, err_body.decode("utf-8", "ignore")
                else:
                    return False, err_body
            except Exception:
                return False, "" if return_data else b""
        except Exception as e:
            self.meta["error"] = str(e)
            if not _doh_retried and "read operation timed out" not in str(e).lower():
                host = urllib.parse.urlparse(url).hostname
                if host and host not in _DOH_CACHE and _resolve_via_doh(host):
                    return self.get_page(url, params=params, post_data=post_data, _doh_retried=True)
            return False, "" if return_data else b""


def _m3u8_has_audio_lang(m3u8_text, target_lang):
    """Returns True if m3u8_text advertises an #EXT-X-MEDIA TYPE=AUDIO track matching target_lang."""
    if not m3u8_text or not target_lang or str(target_lang).strip().lower() == "auto":
        return False
    for raw in str(m3u8_text).splitlines():
        ln = raw.strip()
        if ln.startswith("#EXT-X-MEDIA:") and re.search(r"\bTYPE=AUDIO\b", ln, re.IGNORECASE):
            m_lang = re.search(r'LANGUAGE="([^"]*)"', ln, re.IGNORECASE)
            m_name = re.search(r'NAME="([^"]*)"', ln, re.IGNORECASE)
            if audio_lang_matches(
                target_lang,
                m_lang.group(1) if m_lang else "",
                m_name.group(1) if m_name else "",
            ):
                return True
    return False


def parse_master_m3u8(master_url, m3u8_content, token=""):
    """Parses master.m3u8 content and extracts stream variants (preserving external audio groups)."""
    variants = []
    lines = [line.strip() for line in m3u8_content.splitlines() if line.strip()]

    # Collect external audio #EXT-X-MEDIA lines so single-quality variants retain audio tracks
    audio_lines_by_group = {}
    all_audio_lines = []
    for ln in lines:
        if ln.startswith("#EXT-X-MEDIA:") and re.search(r"\bTYPE=AUDIO\b", ln, re.IGNORECASE):
            m_grp = re.search(r'GROUP-ID="([^"]*)"', ln, re.IGNORECASE)
            grp = m_grp.group(1) if m_grp else ""

            def _abs_audio_uri(m):
                abs_u = urllib.parse.urljoin(master_url, m.group(1))
                if token and "token=" not in abs_u:
                    sep = "&" if "?" in abs_u else "?"
                    abs_u = f"{abs_u}{sep}token={token}"
                return f'URI="{abs_u}"'

            norm_ln = re.sub(r'URI="([^"]+)"', _abs_audio_uri, ln)
            all_audio_lines.append(norm_ln)
            audio_lines_by_group.setdefault(grp, []).append(norm_ln)

    # First option is Auto / Adaptive
    variants.append({
        "label": "Auto (Adaptive Multi-Bitrate)",
        "resolution": "Auto",
        "bandwidth": 0,
        "bandwidth_str": "Auto",
        "codecs": "",
        "url": master_url,
    })

    current_inf = None
    for line in lines:
        if line.startswith("#EXT-X-STREAM-INF:"):
            current_inf = line
        elif current_inf and not line.startswith("#"):
            variant_url = line
            if not variant_url.startswith("http://") and not variant_url.startswith("https://"):
                variant_url = urllib.parse.urljoin(master_url, variant_url)
            if token and "token=" not in variant_url:
                sep = "&" if "?" in variant_url else "?"
                variant_url = f"{variant_url}{sep}token={token}"

            res_m = re.search(r'RESOLUTION=(\d+x\d+)', current_inf)
            bw_m = re.search(r'BANDWIDTH=(\d+)', current_inf)
            codec_m = re.search(r'CODECS="([^"]+)"', current_inf)
            audio_m = re.search(r'\bAUDIO="([^"]+)"', current_inf, re.IGNORECASE)

            res = res_m.group(1) if res_m else ""
            bw = int(bw_m.group(1)) if bw_m else 0
            codecs = codec_m.group(1) if codec_m else ""
            audio_grp = audio_m.group(1) if audio_m else ""

            quality_tag = ""
            if res:
                width, height = [int(x) for x in res.split("x")]
                if height >= 1080 or width >= 1920:
                    quality_tag = "1080p FHD"
                elif height >= 720 or width >= 1280:
                    quality_tag = "720p HD"
                elif height >= 480 or width >= 720:
                    quality_tag = "480p SD"
                elif height >= 240 or width >= 640:
                    quality_tag = "360p/480p SD"
                else:
                    quality_tag = f"{height}p"
            else:
                quality_tag = "Stream"

            bw_str = f"{bw // 1000} Kbps" if bw else ""
            label_parts = [quality_tag]
            if res:
                label_parts.append(f"({res})")
            if bw_str:
                label_parts.append(f"[{bw_str}]")
            label = " ".join(label_parts)

            var_dict = {
                "label": label,
                "resolution": res,
                "bandwidth": bw,
                "bandwidth_str": bw_str,
                "codecs": codecs,
                "url": variant_url,
            }
            grp_audio = audio_lines_by_group.get(audio_grp) if audio_grp else all_audio_lines
            if grp_audio:
                synth_lines = ["#EXTM3U"] + list(grp_audio) + [current_inf, variant_url]
                sep_v = "&" if "?" in master_url else "?"
                var_dict["play_url"] = f"{master_url}{sep_v}_lcv={len(variants)}"
                var_dict["synthetic_m3u8"] = "\n".join(synth_lines) + "\n"

            variants.append(var_dict)
            current_inf = None

    return variants


OPENSUBTITLES_LANG_MAP = {
    "ar": ("ara", "ar"),
    "en": ("eng", "en"),
    "de": ("ger", "de"),
    "fr": ("fre", "fr"),
    "it": ("ita", "it"),
    "sp": ("spa", "es"),
    "es": ("spa", "es"),
    "tr": ("tur", "tr"),
    "sq": ("alb", "sq"),
    "al": ("alb", "sq"),
    "sr": ("scc", "sr"),
    "hr": ("hrv", "hr"),
    "el": ("ell", "el"),
    "gr": ("ell", "el"),
    "ro": ("rum", "ro"),
    "rum": ("rum", "ro"),
    "ron": ("rum", "ro"),
    "bg": ("bul", "bg"),
    "bul": ("bul", "bg"),
    "pt": ("por", "pt"),
    "por": ("por", "pt"),
    "pob": ("pob", "pt"),
    "pb": ("pob", "pt"),
}


def fetch_opensubtitles(imdb_id, season=None, episode=None, lang=None):
    """Fetches subtitle options from OpenSubtitles using proper ISO 639-2 language IDs."""
    if not imdb_id:
        return []
    if not lang:
        try:
            from .res_utils import get_sub_lang
            lang = get_sub_lang()
        except Exception:
            lang = "ar"
    clean_imdb = imdb_id.replace("tt", "")
    sub_results = []
    client = DedicatedHttpClient()
    for raw_code in str(lang).split(","):
        lang_code = raw_code.strip().lower()
        if lang_code not in OPENSUBTITLES_LANG_MAP:
            continue
        iso3, iso2 = OPENSUBTITLES_LANG_MAP[lang_code]
        norm_lang = "sp" if lang_code == "es" else lang_code
        url = f"https://rest.opensubtitles.org/search/imdbid-{clean_imdb}/sublanguageid-{iso3}"
        if season and episode:
            url = f"https://rest.opensubtitles.org/search/imdbid-{clean_imdb}/season-{season}/episode-{episode}/sublanguageid-{iso3}"
        try:
            sts, data_str = client.get_page(url, {"header": {"X-User-Agent": "trailers.to-UA"}, "timeout": 6})
            if sts and data_str:
                items = json.loads(data_str)
                if isinstance(items, list):
                    matched = 0
                    for item in items:
                        # Strictly verify returned subtitle language matches requested ISO3/ISO2
                        item_iso3 = str(item.get("SubLanguageID") or "").strip().lower()
                        item_iso2 = str(item.get("ISO639") or "").strip().lower()
                        if item_iso3 and item_iso3 != iso3 and item_iso2 != iso2:
                            continue
                        name = item.get("SubFileName") or item.get("MovieReleaseName") or f"{norm_lang.upper()} Subtitle"
                        link = item.get("SubDownloadLink") or item.get("ZipDownloadLink")
                        if not link:
                            continue
                        if link.endswith(".gz"):
                            link = link[:-3]
                        sub_results.append({
                            "language": norm_lang,
                            "name": name,
                            "url": link,
                            "format": item.get("SubFormat", "srt")
                        })
                        log_info("[LukaConnect] [SUBS] Found [%s] %s -> %s", norm_lang.upper(), name, link)
                        matched += 1
                        if matched >= 10:
                            break
        except Exception as e:
            log_warn("[LukaConnect] [SUBS] OpenSubtitles query error (%s): %s", iso3, e)
    return sub_results


def parse_vsembed_input(raw_input, default_type="movie", default_season=None, default_episode=None):
    """
    Parses any vsembed.ru URL, embed path, or direct ID into:
    (media_id, media_type, season, episode)
    """
    s = str(raw_input).strip()
    media_id = s
    media_type = default_type or "movie"
    season = default_season
    episode = default_episode

    m_imdb = re.search(r'[?&]imdb=([a-zA-Z0-9]+)', s)
    m_tmdb = re.search(r'[?&]tmdb=([0-9]+)', s)
    m_season = re.search(r'[?&]season=(\d+)', s)
    m_ep = re.search(r'[?&]episode=(\d+)', s)

    if m_imdb or m_tmdb:
        media_id = m_imdb.group(1) if m_imdb else m_tmdb.group(1)
        if "/tv" in s or "type=tv" in s:
            media_type = "tv"
        elif "/movie" in s or "type=movie" in s:
            media_type = "movie"
        if m_season:
            season = int(m_season.group(1))
        if m_ep:
            episode = int(m_ep.group(1))
        return media_id, media_type, season, episode

    m_path = re.search(r'/(?:embed/)?(?:player/)?(movie|tv)/([a-zA-Z0-9]+)(?:[/-](\d+))?(?:[/-](\d+))?', s)
    if m_path:
        media_type = m_path.group(1)
        media_id = m_path.group(2)
        if m_path.group(3):
            season = int(m_path.group(3))
        if m_path.group(4):
            episode = int(m_path.group(4))
        return media_id, media_type, season, episode

    return media_id, media_type, season, episode


def _try_system_urlparser(base_url):
    """
    Attempts to resolve using system urlparser (IPTVPlayer) if installed on the STB.
    Returns (True, stream_data) on success, or (False, None) if not available or failed.
    """
    try:
        from Plugins.Extensions.urlparser import urlparser  # type: ignore
    except ImportError:
        try:
            from Plugins.Extensions.IPTVPlayer.libs.urlparser import urlparser  # type: ignore
        except ImportError:
            log_info("[LukaConnect] [SYSTEM] No system urlparser found; using dedicated engine.")
            return False, None

    try:
        log_info("[LukaConnect] [SYSTEM] Found system urlparser module! Calling up.parserVIDSRC(%s)...", base_url)
        up = urlparser()
        urltab = up.parserVIDSRC(base_url)
        log_info("[LukaConnect] [SYSTEM] urlparser.parserVIDSRC returned: %r (count=%d)", urltab, len(urltab) if isinstance(urltab, list) else 0)
        if urltab and isinstance(urltab, list):
            first = urltab[0]
            surl = first.get("url")
            meta = getattr(surl, "meta", {}) if hasattr(surl, "meta") else {}
            raw_url = str(surl)
            variants = []
            for item in urltab:
                u = str(item.get("url", ""))
                name = item.get("name", "Stream")
                variants.append({
                    "label": name,
                    "resolution": name,
                    "bandwidth": 0,
                    "bandwidth_str": "",
                    "codecs": "",
                    "url": u
                })
            sub_tracks = meta.get("external_sub_tracks", [])
            headers = {
                "User-Agent": meta.get("User-Agent", DEFAULT_USER_AGENT),
                "Referer": meta.get("Referer", "https://vsembed.ru/"),
                "Origin": meta.get("Origin", "https://vsembed.ru")
            }
            log_info("[LukaConnect] [SYSTEM] Successfully resolved via system urlparser! Master URL: %s", raw_url[:80])
            return True, {
                "title": "LukaConnect Stream",
                "imdb_id": "",
                "backdrop": "",
                "master_url": raw_url,
                "variants": variants,
                "subtitles": sub_tracks,
                "file_name": "video.mp4",
                "all_stream_servers": [str(x.get("url")) for x in urltab],
                "headers": headers
            }
        else:
            log_warn("[LukaConnect] [SYSTEM] System urlparser returned empty list; switching to dedicated resolver.")
    except Exception as e:
        log_warn("[LukaConnect] [SYSTEM] System urlparser raised exception: %s; switching to dedicated resolver.", e)

    return False, None


_GLOBAL_VIDSRC_TOKEN = None  # (token, expire_timestamp)

# ---------------------------------------------------------------------------
# Pure-Python AES-256-CTR / GCM Decryptor (Zero External Dependencies)
# ---------------------------------------------------------------------------
_AES_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_AES_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40)


def _xtime(a):
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else ((a << 1) & 0xFF)


def _aes256_key_expansion(key):
    w = list(key)
    rcon_idx = 0
    while len(w) < 240:
        temp = w[-4:]
        if len(w) % 32 == 0:
            temp = [_AES_SBOX[temp[1]] ^ _AES_RCON[rcon_idx], _AES_SBOX[temp[2]], _AES_SBOX[temp[3]], _AES_SBOX[temp[0]]]
            rcon_idx += 1
        elif len(w) % 32 == 16:
            temp = [_AES_SBOX[b] for b in temp]
        for i in range(4):
            w.append(w[-32] ^ temp[i])
    return w


def _aes256_encrypt_block(block16, rk):
    s = list(block16)
    for i in range(16):
        s[i] ^= rk[i]
    for rnd in range(1, 15):
        s = [_AES_SBOX[b] for b in s]
        s[1], s[5], s[9], s[13] = s[5], s[9], s[13], s[1]
        s[2], s[6], s[10], s[14] = s[10], s[14], s[2], s[6]
        s[3], s[7], s[11], s[15] = s[15], s[3], s[7], s[11]
        if rnd < 14:
            for col in range(0, 16, 4):
                a, b, c, d = s[col], s[col + 1], s[col + 2], s[col + 3]
                t = a ^ b ^ c ^ d
                s[col] ^= t ^ _xtime(a ^ b)
                s[col + 1] ^= t ^ _xtime(b ^ c)
                s[col + 2] ^= t ^ _xtime(c ^ d)
                s[col + 3] ^= t ^ _xtime(d ^ a)
        base = rnd * 16
        for i in range(16):
            s[i] ^= rk[base + i]
    return bytes(s)


def _aes256_gcm_decrypt(raw_bytes, key_bytes):
    if len(raw_bytes) < 28:
        raise ValueError("Encrypted payload too short")
    iv = raw_bytes[:12]
    ct = raw_bytes[12:-16]
    rk = _aes256_key_expansion(key_bytes)
    out = bytearray()
    counter = 2
    for off in range(0, len(ct), 16):
        ctr_block = iv + struct.pack(">I", counter)
        ks = _aes256_encrypt_block(ctr_block, rk)
        chunk = ct[off:off + 16]
        out.extend(chunk[i] ^ ks[i] for i in range(len(chunk)))
        counter = (counter + 1) & 0xFFFFFFFF
    return bytes(out)


_AES_INV_SBOX = [0] * 256
for _sb_idx, _sb_val in enumerate(_AES_SBOX):
    _AES_INV_SBOX[_sb_val] = _sb_idx


def _gf_mul(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        a = _xtime(a)
        b >>= 1
    return p


def _aes256_decrypt_block(block16, rk):
    s = list(block16)
    base = 14 * 16
    for i in range(16):
        s[i] ^= rk[base + i]
    for rnd in range(13, -1, -1):
        s[1], s[5], s[9], s[13] = s[13], s[1], s[5], s[9]
        s[2], s[6], s[10], s[14] = s[10], s[14], s[2], s[6]
        s[3], s[7], s[11], s[15] = s[7], s[11], s[15], s[3]
        s = [_AES_INV_SBOX[b] for b in s]
        base = rnd * 16
        for i in range(16):
            s[i] ^= rk[base + i]
        if rnd > 0:
            for col in range(0, 16, 4):
                a, b, c, d = s[col], s[col + 1], s[col + 2], s[col + 3]
                s[col]     = _gf_mul(a, 14) ^ _gf_mul(b, 11) ^ _gf_mul(c, 13) ^ _gf_mul(d, 9)
                s[col + 1] = _gf_mul(a, 9)  ^ _gf_mul(b, 14) ^ _gf_mul(c, 11) ^ _gf_mul(d, 13)
                s[col + 2] = _gf_mul(a, 13) ^ _gf_mul(b, 9)  ^ _gf_mul(c, 14) ^ _gf_mul(d, 11)
                s[col + 3] = _gf_mul(a, 11) ^ _gf_mul(b, 13) ^ _gf_mul(c, 9)  ^ _gf_mul(d, 14)
    return bytes(s)


def _evp_kdf(passphrase_bytes, salt8):
    d = b""
    last = b""
    while len(d) < 48:
        last = hashlib.md5(last + passphrase_bytes + salt8).digest()
        d += last
    return d[:32], d[32:48]


_NXSHA_PASS = b"38c8cd65d781936f4b9fe1fd985234fd7335699855051abf76ea3493bcfc0120"


def _nxsha_encrypt(payload_dict):
    data = dict(payload_dict)
    data["_req_ts"] = int(time.time() * 1000)
    data["_req_salt"] = f"{int(time.monotonic() * 1000000) & 0xFFFFFFFF:08x}"
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    pad_len = 16 - (len(raw) % 16)
    raw += bytes([pad_len] * pad_len)
    salt = os.urandom(8)
    key, iv = _evp_kdf(_NXSHA_PASS, salt)
    rk = _aes256_key_expansion(key)
    out = bytearray()
    prev = iv
    for off in range(0, len(raw), 16):
        blk = bytes(raw[off + i] ^ prev[i] for i in range(16))
        enc = _aes256_encrypt_block(blk, rk)
        out.extend(enc)
        prev = enc
    b64 = base64.b64encode(b"Salted__" + salt + bytes(out)).decode("ascii")
    return b64.replace("+", "-").replace("/", "_").rstrip("=")


def _nxsha_decrypt(b64_str):
    s = str(b64_str or "").replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    raw = base64.b64decode(s)
    if len(raw) < 32 or raw[:8] != b"Salted__":
        raise ValueError("Invalid Nxsha cipher payload")
    salt = raw[8:16]
    ct = raw[16:]
    key, iv = _evp_kdf(_NXSHA_PASS, salt)
    rk = _aes256_key_expansion(key)
    out = bytearray()
    prev = iv
    for off in range(0, len(ct), 16):
        blk = ct[off:off + 16]
        dec = _aes256_decrypt_block(blk, rk)
        out.extend(dec[i] ^ prev[i] for i in range(16))
        prev = blk
    pad_len = out[-1]
    if 1 <= pad_len <= 16:
        out = out[:-pad_len]
    return json.loads(bytes(out).decode("utf-8"))


VIDSPARK_SERVERS = {
    "nova": {"source": "vidly", "label": "Vidspark — Nova"},
    "zenith": {"source": "f3xr", "label": "Vidspark — Zenith"},
    "raven": {"source": "j5wq", "label": "Vidspark — Raven"},
    "comet": {"source": "q7mv", "label": "Vidspark — Comet"},
}
NXSHA_SERVERS = {
    "hotstar": {"label": "Hotstar", "preferred_host": "qsply",  "lang": ""},
    "netflix": {"label": "Netflix", "preferred_host": "zetply", "lang": ""},
    "prime":   {"label": "Prime",   "preferred_host": "orvid",  "lang": ""},
    "nxsha":   {"label": "Nxsha",   "preferred_host": "",       "lang": ""},
    "nx_ar":   {"label": "Arabic [Multi-Lang]",  "preferred_host": "", "lang": "ar"},
    "nx_hi":   {"label": "Hindi [Multi-Lang]",   "preferred_host": "", "lang": "hi"},
    "nx_es":   {"label": "Spanish [Multi-Lang]", "preferred_host": "", "lang": "es"},
    "nx_fr":   {"label": "French [Multi-Lang]",  "preferred_host": "", "lang": "fr"},
    "nx_de":   {"label": "German [Multi-Lang]",  "preferred_host": "", "lang": "de"},
    "nx_it":   {"label": "Italian [Multi-Lang]", "preferred_host": "", "lang": "it"},
    "nx_tr":   {"label": "Turkish [Multi-Lang]", "preferred_host": "", "lang": "tr"},
    "nx_ru":   {"label": "Russian [Multi-Lang]", "preferred_host": "", "lang": "ru"},
}
_VIDSPARK_PLAYER_KEY = "3a67e8866ae1d2bb9e81fe7f73315a56eb3bdf5e3e755c7554c8be6910aa6b13"
_VIDSPARK_AES_KEY = bytes.fromhex("79f8dd4e6917a0b9de2574f99db9d06ccbc18d2b7dc1bf1f3ca91c056987b4cf")
_AUTO_SERVER_ORDER = ("vidsrc", "nova", "zenith", "raven", "hotstar", "comet")
_WASM_CACHE = {}

_LANG_KEYWORD_MAP = {
    "ar": ("arabic", "arab", "[ar]"),
    "hi": ("hindi", "hin", "[hi]"),
    "es": ("spanish", "espanol", "latino", "[es]"),
    "fr": ("french", "francais", "vf", "vostfr", "[fr]"),
    "de": ("german", "deutsch", "[de]"),
    "it": ("italian", "italiano", "[it]"),
    "tr": ("turkish", "turkce", "[tr]"),
    "ru": ("russian", "rus", "[ru]"),
    "en": ("english", "eng", "[en]"),
}

_TRACK_LANG_PREFIX_MAP = {
    "arabic": "ar",
    "english": "en",
    "german": "de",
    "deutsch": "de",
    "french": "fr",
    "francais": "fr",
    "italian": "it",
    "italiano": "it",
    "spanish": "sp",
    "espanol": "sp",
    "turkish": "tr",
    "turkce": "tr",
    "albanian": "sq",
    "shqip": "sq",
    "serbian": "sr",
    "croatian": "hr",
    "greek": "el",
    "romanian": "ro",
    "romana": "ro",
    "română": "ro",
    "bulgarian": "bg",
    "български": "bg",
    "portuguese": "pt",
    "portugues": "pt",
    "português": "pt",
}


def _normalize_track_lang(raw_label):
    s = str(raw_label or "").strip().lower()
    for name, code in _TRACK_LANG_PREFIX_MAP.items():
        if name in s:
            return code
    return (s[:2] or "und")


def _ensure_tmdb_id(media_id, media_type="movie"):
    s = str(media_id).strip()
    if s.isdigit():
        return s
    if s.startswith("tt"):
        try:
            try:
                from .tmdb_imdb import TMDB_API_KEY
            except ImportError:
                from tmdb_imdb import TMDB_API_KEY
            find_url = f"https://api.themoviedb.org/3/find/{s}?api_key={TMDB_API_KEY}&external_source=imdb_id"
            client = DedicatedHttpClient()
            sts, data = client.get_page(find_url, {"timeout": 8})
            if sts and data:
                js = json.loads(data)
                key = "tv_results" if media_type == "tv" else "movie_results"
                res = js.get(key) or js.get("movie_results") or js.get("tv_results") or []
                if res and isinstance(res, list) and res[0].get("id"):
                    return str(res[0]["id"])
        except Exception as e:
            log_warn("[LukaConnect] IMDb->TMDb lookup failed for %s: %s", s, e)
    return s


def _nxsha_fetch_sources(tmdb_id, imdb_id, media_type, season, episode, scraper, ex_lang=True, timeout=8):
    client = DedicatedHttpClient()
    http_hdr = client.get_default_header()
    ahdr = dict(http_hdr)
    ahdr.update({"Referer": "https://nxsha.space/", "Origin": "https://nxsha.space", "Accept": "application/json"})
    payload = {
        "ex_lang": bool(ex_lang),
        "provider": scraper,
        "tmdbId": str(tmdb_id),
        "imdb_id": imdb_id or "",
        "type": "tv" if media_type == "tv" else "movie",
    }
    if media_type == "tv":
        payload["season"] = int(season or 1)
        payload["episode"] = int(episode or 1)
    q_param = urllib.parse.quote(_nxsha_encrypt(payload))
    sts, body = client.get_page(f"https://nxsha.space/api/sources?q={q_param}", {"header": ahdr, "timeout": timeout})
    if not sts or not body:
        return []
    js = json.loads(body)
    dec = _nxsha_decrypt(js["_hash"]) if isinstance(js, dict) and js.get("_hash") else js
    raw_sources = dec.get("sources") if isinstance(dec, dict) else []
    if not isinstance(raw_sources, list):
        return []
    valid = []
    for s in raw_sources:
        if not isinstance(s, dict):
            continue
        u = str(s.get("url") or "").strip()
        if not u.startswith(("http://", "https://")) or s.get("isEmbed"):
            continue
        valid.append(s)
    return valid


def scan_nxsha_hosts(media_id, media_type="movie", season=None, episode=None, preferred_host="", preferred_lang="", max_hosts=12, max_workers=6, on_progress=None):
    """
    Scans nxsha.space server providers concurrently and returns ready hosting sites
    (e.g. CastVid, Nitro - [Multi-Lang], AwsPly-[Multi-Lang], Icemango, StremFx, Vixo).
    """
    def _emit(done, total, ready_list, cur_name):
        if on_progress is not None:
            try:
                on_progress(done, total, list(ready_list), str(cur_name or ""))
            except Exception:
                pass

    raw_id = str(media_id).strip()
    imdb_id = raw_id if raw_id.startswith("tt") else ""
    _emit(0, 0, [], "Resolving media ID")
    tmdb_id = _ensure_tmdb_id(raw_id, media_type)
    if not str(tmdb_id).isdigit():
        raise RuntimeError(f"Could not resolve TMDb ID for {media_id}")

    type_str = "tv" if media_type == "tv" else "movie"
    client = DedicatedHttpClient()
    http_hdr = client.get_default_header()
    ahdr = dict(http_hdr)
    ahdr.update({"Referer": "https://nxsha.space/", "Origin": "https://nxsha.space", "Accept": "application/json"})

    _emit(0, 0, [], "Loading server directory")
    srv_payload = {
        "tmdbId": str(tmdb_id),
        "imdb_id": imdb_id,
        "type": type_str,
        "season": int(season or 1) if type_str == "tv" else None,
        "episode": int(episode or 1) if type_str == "tv" else None,
    }
    q_srv = urllib.parse.quote(_nxsha_encrypt(srv_payload))
    sts, body = client.get_page(f"https://nxsha.space/api/servers?q={q_srv}", {"header": ahdr, "timeout": 10})
    if not sts or not body:
        raise RuntimeError("Nxsha server directory unavailable")

    js = json.loads(body)
    dec = _nxsha_decrypt(js["_hash"]) if isinstance(js, dict) and js.get("_hash") else js
    raw_servers = dec.get("servers") if isinstance(dec, dict) else []
    if not isinstance(raw_servers, list):
        raw_servers = []

    pref_l = str(preferred_host or "").strip().lower()
    fast_hosts = {"castle": 1, "nitro": 2, "icemango": 3, "awsind": 4, "streamflix": 5, "purstream": 6, "vixolity": 7, "mhbox": 8}

    def _rank(item):
        name = str(item.get("name") or "")
        nl = name.lower()
        sc = str(item.get("scraper") or "").lower()
        if pref_l and (pref_l in nl or pref_l in sc):
            return (0, int(item.get("position") or 0))
        if sc in fast_hosts:
            return (1, fast_hosts[sc], int(item.get("position") or 0))
        if "multi-lang" in nl:
            return (2, int(item.get("position") or 0))
        return (3, int(item.get("high_priority") or 99), int(item.get("position") or 0))

    candidates = []
    seen_sc = set()
    for srv in raw_servers:
        if not isinstance(srv, dict) or srv.get("isDisable"):
            continue
        sc = str(srv.get("scraper") or "").strip().lower()
        if not sc or "febbox" in sc or sc in seen_sc:
            continue
        types = srv.get("types") or ["movie", "tv"]
        if type_str not in types:
            continue
        if str(srv.get("status") or "online").lower() == "offline":
            continue
        seen_sc.add(sc)
        candidates.append(srv)

    candidates.sort(key=_rank)
    candidates = candidates[:max_hosts]
    total_cand = len(candidates)
    log_info("[LukaConnect] [NXSHA] Scanning %d hosting sites for TMDb %s (%s)...", total_cand, tmdb_id, type_str)
    _emit(0, total_cand, [], "Probing hosting sites")

    ready_hosts = []

    def _verify_host_sources(sources_list):
        """Verify at least one source returns a live #EXTM3U playlist or valid MP4."""
        probe_client = DedicatedHttpClient()
        base_hdr = probe_client.get_default_header()
        verified = []
        for idx_s, s in enumerate(sources_list):
            if idx_s >= 2 and verified:
                verified.append(s)
                continue
            su = str(s.get("url") or "").strip()
            sh = s.get("headers") if isinstance(s.get("headers"), dict) else {}
            ph = dict(base_hdr)
            ph.update({
                "Referer": sh.get("Referer") or "https://nxsha.space/",
                "Origin": sh.get("Origin") or "https://nxsha.space",
            })
            if idx_s < 2:
                sts_p, body_p = probe_client.get_page(su, {"header": ph, "timeout": 6})
                stype = str(s.get("type") or "").lower()
                is_mp4 = stype == "mp4" or ".mp4" in su.split("?")[0].lower()
                if sts_p and (("#EXTM3U" in body_p) or (is_mp4 and len(body_p) > 0)):
                    verified.append(s)
                else:
                    log_warn(
                        "[LukaConnect] [NXSHA] Dropping dead/invalid source (%s) HTTP=%s err=%s",
                        su[:60], probe_client.meta.get("status_code"), probe_client.meta.get("error"),
                    )
            else:
                verified.append(s)
        return verified

    def _probe(srv_item):
        sc = str(srv_item.get("scraper") or "").strip()
        sources = _nxsha_fetch_sources(tmdb_id, imdb_id, type_str, season, episode, sc, ex_lang=True, timeout=8)
        if not sources:
            return None
        verified = _verify_host_sources(sources)
        if not verified:
            log_warn("[LukaConnect] [NXSHA] Filtered out broken host '%s' (%s)", srv_item.get("name"), sc)
            return None
        return {
            "id": sc,
            "name": str(srv_item.get("name") or sc),
            "country": str(srv_item.get("country") or "us").lower(),
            "quality": str(srv_item.get("quality") or "HD"),
            "sources": verified,
            "_rank": _rank(srv_item),
        }

    done_count = 0
    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, total_cand or 1))) as pool:
        futs = {pool.submit(_probe, srv): str(srv.get("name") or srv.get("scraper") or "Host") for srv in candidates}
        for fut in as_completed(futs):
            done_count += 1
            cur_nm = futs[fut]
            try:
                res = fut.result()
                if res:
                    ready_hosts.append(res)
            except Exception:
                pass
            ready_hosts.sort(key=lambda h: h.get("_rank", (9, 99)))
            _emit(done_count, total_cand, [h["name"] for h in ready_hosts], cur_nm)

    ready_hosts.sort(key=lambda h: h.get("_rank", (9, 99)))
    for h in ready_hosts:
        h.pop("_rank", None)
    log_info("[LukaConnect] [NXSHA] Found %d ready hosting sites: %s", len(ready_hosts), [h["name"] for h in ready_hosts])
    return ready_hosts


def _pick_preferred_nxsha_sources(sources, preferred_lang=""):
    pl = str(preferred_lang or "").strip().lower()
    if not pl:
        pl = get_audio_lang()
        if pl not in _LANG_KEYWORD_MAP:
            pl = "en"

    kws = _LANG_KEYWORD_MAP.get(pl, ())
    en_kws = _LANG_KEYWORD_MAP.get("en", ())

    def _score(idx_src):
        idx, src = idx_src
        lbl = str(src.get("label") or src.get("quality") or "").lower()
        is_pref = 0 if (kws and any(k in lbl for k in kws)) else 1
        is_en = 0 if (en_kws and any(k in lbl for k in en_kws)) else 1
        is_1080 = 0 if "1080" in lbl else 1
        return (is_pref, is_en, is_1080, idx)

    return [src for _, src in sorted(enumerate(sources), key=_score)]


def _build_nxsha_stream_data(host_entry, media_id, media_type, season, episode, server_id, all_ready_hosts=None, preferred_lang=""):
    raw_sources = _pick_preferred_nxsha_sources(host_entry.get("sources") or [], preferred_lang=preferred_lang)
    if not raw_sources:
        raise RuntimeError(f"{host_entry.get('name', 'Host')} has no playable streams")

    srv_meta = NXSHA_SERVERS.get(server_id, {"label": "Nxsha", "lang": ""})
    host_name = host_entry.get("name") or host_entry.get("id") or "Host"
    client = DedicatedHttpClient()
    default_ua = client.get_default_header()["User-Agent"]

    variants = []
    for src in raw_sources:
        u = str(src.get("url") or "").strip()
        lbl = str(src.get("label") or src.get("quality") or host_name).strip()
        hdrs = src.get("headers") if isinstance(src.get("headers"), dict) else {}
        v_hdrs = {
            "User-Agent": hdrs.get("User-Agent") or default_ua,
            "Referer": hdrs.get("Referer") or "https://nxsha.space/",
            "Origin": hdrs.get("Origin") or "https://nxsha.space",
        }
        res_tag = "1080p" if "1080" in lbl else ("720p" if "720" in lbl else "HD")
        variants.append({
            "label": f"{lbl}  [{host_name}]",
            "resolution": res_tag,
            "bandwidth": 0,
            "bandwidth_str": lbl,
            "codecs": "",
            "url": u,
            "headers": v_hdrs,
        })

    first_hdrs = variants[0]["headers"]
    master_url = variants[0]["url"]
    master_m3u8_text = ""
    # If host returned a single master playlist, parse quality variants and preserve audio groups
    if len(variants) == 1 and ".m3u8" in master_url.lower():
        try:
            sts_m, m3u8_text = client.get_page(master_url, {"header": first_hdrs, "timeout": 10})
            if sts_m and m3u8_text and "#EXT-X-STREAM-INF:" in m3u8_text:
                master_m3u8_text = m3u8_text
                if "#EXT-X-MEDIA:TYPE=AUDIO" in m3u8_text:
                    variants[0]["label"] = f"Auto (Master + Multi-Audio)  [{host_name}]"
                    variants[0]["resolution"] = "Auto"
                else:
                    parsed = parse_master_m3u8(master_url, m3u8_text, token="")
                    if len(parsed) > 1:
                        variants = parsed
        except Exception:
            pass

    raw_id = str(media_id).strip()
    resolved_imdb = raw_id if raw_id.startswith("tt") else ""
    tmdb_id = _ensure_tmdb_id(raw_id, media_type)
    if not resolved_imdb and str(tmdb_id).isdigit():
        try:
            try:
                from .tmdb_imdb import TMDB_API_KEY
            except ImportError:
                from tmdb_imdb import TMDB_API_KEY
            ext_u = f"https://api.themoviedb.org/3/{'tv' if media_type == 'tv' else 'movie'}/{tmdb_id}/external_ids?api_key={TMDB_API_KEY}"
            sts_e, edata = client.get_page(ext_u, {"timeout": 6})
            if sts_e and edata:
                resolved_imdb = json.loads(edata).get("imdb_id") or ""
        except Exception:
            pass

    sub_tracks = []
    if resolved_imdb:
        try:
            sub_tracks.extend(fetch_opensubtitles(resolved_imdb, season=season, episode=episode))
        except Exception:
            pass

    return {
        "title": f"LukaConnect ({media_id})",
        "imdb_id": resolved_imdb,
        "backdrop": "",
        "master_url": master_url,
        "master_m3u8": master_m3u8_text,
        "token": "",
        "variants": variants,
        "subtitles": sub_tracks,
        "file_name": f"LukaConnect_{tmdb_id}.mp4",
        "all_stream_servers": [v["url"] for v in variants],
        "headers": first_hdrs,
        "server_id": server_id,
        "server_name": f"{srv_meta['label']} ({host_name})",
        "host_id": host_entry.get("id", ""),
        "host_name": host_name,
        "hosting_sites": all_ready_hosts if all_ready_hosts is not None else [host_entry],
        "media_id": raw_id,
        "media_type": media_type,
        "season": season,
        "episode": episode,
    }


def _resolve_nxsha_server(media_id, media_type="movie", season=None, episode=None, server_id="hotstar", host=None):
    srv_meta = NXSHA_SERVERS.get(server_id, {"label": "Nxsha", "preferred_host": "", "lang": ""})
    pref_host_override = ""
    if host:
        if isinstance(host, dict) and host.get("sources"):
            return _build_nxsha_stream_data(
                host, media_id, media_type, season, episode,
                server_id=server_id, all_ready_hosts=None, preferred_lang=srv_meta.get("lang", "")
            )
        sc = str(host.get("id") if isinstance(host, dict) else host).strip()
        raw_id = str(media_id).strip()
        imdb_id = raw_id if raw_id.startswith("tt") else ""
        tmdb_id = _ensure_tmdb_id(raw_id, media_type)
        sources = _nxsha_fetch_sources(tmdb_id, imdb_id, "tv" if media_type == "tv" else "movie", season, episode, sc, ex_lang=True, timeout=10)
        if sources:
            try:
                from .res_utils import STREAM_HOST_CHOICES
                host_label = dict(STREAM_HOST_CHOICES).get(sc, sc)
            except Exception:
                host_label = sc
            host_entry = {
                "id": sc,
                "name": (host.get("name") if isinstance(host, dict) else None) or host_label,
                "country": (host.get("country") if isinstance(host, dict) else "us") or "us",
                "quality": "HD",
                "sources": sources,
            }
            return _build_nxsha_stream_data(
                host_entry, media_id, media_type, season, episode,
                server_id=server_id, all_ready_hosts=None, preferred_lang=srv_meta.get("lang", "")
            )
        log_warn("[LukaConnect] [NXSHA] Preferred host '%s' returned no streams; scanning fallback hosts...", sc)
        pref_host_override = sc

    ready_hosts = scan_nxsha_hosts(
        media_id, media_type=media_type, season=season, episode=episode,
        preferred_host=pref_host_override or srv_meta.get("preferred_host", ""),
        preferred_lang=srv_meta.get("lang", ""),
    )
    if not ready_hosts:
        raise RuntimeError(f"{srv_meta['label']}: No active hosting sites returned streams.")
    return _build_nxsha_stream_data(
        ready_hosts[0], media_id, media_type, season, episode,
        server_id=server_id, all_ready_hosts=ready_hosts, preferred_lang=srv_meta.get("lang", "")
    )


def _resolve_vidspark_server(media_id, media_type="movie", season=None, episode=None, server_id="nova"):
    srv_info = VIDSPARK_SERVERS[server_id]
    src_key = srv_info["source"]
    srv_label = srv_info["label"]
    tmdb_id = _ensure_tmdb_id(media_id, media_type)
    if not str(tmdb_id).isdigit():
        raise RuntimeError(f"{srv_label}: Could not resolve TMDb ID for {media_id}")

    type_str = "tv" if media_type == "tv" else "movie"
    client = DedicatedHttpClient()
    http_hdr = client.get_default_header()

    if type_str == "tv":
        s_num = int(season or 1)
        ep_num = int(episode or 1)
        api_url = f"https://vidnest.pro/api/stream/v1/tv/{tmdb_id}/{s_num}/{ep_num}"
        ref_url = f"https://vidnest.pro/tv/{tmdb_id}/{s_num}/{ep_num}"
    else:
        api_url = f"https://vidnest.pro/api/stream/v1/movie/{tmdb_id}"
        ref_url = f"https://vidnest.pro/movie/{tmdb_id}"
    if src_key != "vidly":
        api_url += f"?source={src_key}"

    ahdr = dict(http_hdr)
    ahdr.update({
        "x-player-key": _VIDSPARK_PLAYER_KEY,
        "Referer": ref_url,
        "Origin": "https://vidnest.pro",
        "Accept": "application/json",
    })
    log_info("[LukaConnect] [%s] Querying %s", srv_label, api_url)
    sts, body = client.get_page(api_url, {"header": ahdr, "timeout": 6, "connect_timeout": 3})
    if not sts or not body:
        code = client.meta.get("status_code") or client.meta.get("error") or "No response"
        client.close()
        raise RuntimeError(f"{srv_label} unavailable ({code})")

    try:
        js = json.loads(body)
    except Exception as e:
        client.close()
        raise RuntimeError(f"{srv_label} invalid JSON: {e}")

    sources = js.get("sources") or []
    if not sources or not isinstance(sources, list):
        client.close()
        raise RuntimeError(f"{srv_label} returned no sources")

    enc_link = sources[0].get("link") or ""
    if not enc_link:
        client.close()
        raise RuntimeError(f"{srv_label} source missing link")

    if enc_link.startswith(("http://", "https://")):
        stream_url = enc_link.strip()
    else:
        pad = "=" * (-len(enc_link) % 4)
        raw_bytes = base64.urlsafe_b64decode((enc_link + pad).encode("ascii"))
        dec_bytes = _aes256_gcm_decrypt(raw_bytes, _VIDSPARK_AES_KEY)
        stream_url = dec_bytes.decode("utf-8", errors="ignore").strip()

    if stream_url.startswith("{"):
        try:
            lj = json.loads(stream_url)
            stream_url = lj.get("url") or lj.get("file") or lj.get("link") or ""
        except Exception:
            pass

    if not stream_url.startswith(("http://", "https://")):
        client.close()
        raise RuntimeError(f"{srv_label} decrypted invalid stream URL")

    stream_headers = {
        "User-Agent": http_hdr["User-Agent"],
        "Referer": "https://vidnest.pro/",
        "Origin": "https://vidnest.pro",
    }
    mhdr = dict(http_hdr)
    mhdr.update({"Referer": "https://vidnest.pro/", "Origin": "https://vidnest.pro"})
    sts_m, m3u8_text = client.get_page(stream_url, {"header": mhdr, "timeout": 6, "connect_timeout": 3})
    code_m = client.meta.get("status_code")
    client.close()
    if not sts_m or not m3u8_text or "#EXTM3U" not in m3u8_text:
        raise RuntimeError(f"{srv_label} playlist rejected (HTTP {code_m or 'error'})")

    variants = parse_master_m3u8(stream_url, m3u8_text, token="")
    if len(variants) == 1:
        variants[0]["label"] = f"HD Stream ({srv_label})"
        variants[0]["resolution"] = "HD"

    sub_tracks = []
    for tr in (sources[0].get("tracks") or []):
        if isinstance(tr, dict):
            surl = tr.get("file") or tr.get("url")
            if surl:
                lbl = tr.get("label") or tr.get("lang") or "Subtitle"
                sub_tracks.append({
                    "language": _normalize_track_lang(lbl),
                    "name": f"{lbl} ({srv_info['label'].split(' ')[0]})",
                    "url": surl,
                    "format": "vtt" if ".vtt" in surl else "srt",
                })

    resolved_imdb = js.get("imdb_id") or (str(media_id) if str(media_id).startswith("tt") else "")
    if resolved_imdb:
        def _vidspark_subs_worker():
            try:
                extra = fetch_opensubtitles(resolved_imdb, season=season, episode=episode)
                if extra:
                    sub_tracks.extend(extra)
            except Exception:
                pass

        threading.Thread(target=_vidspark_subs_worker, daemon=True).start()

    title = js.get("title") or f"LukaConnect ({media_id})"
    log_info("[LukaConnect] [%s] Resolved live stream for %s (%d variants, %d subs)", srv_label, title, len(variants), len(sub_tracks))
    return {
        "title": title,
        "imdb_id": resolved_imdb,
        "backdrop": "",
        "master_url": stream_url,
        "master_m3u8": m3u8_text,
        "token": "",
        "variants": variants,
        "subtitles": sub_tracks,
        "file_name": f"{title}.mp4",
        "all_stream_servers": [stream_url],
        "headers": stream_headers,
        "server_id": server_id,
        "server_name": srv_label,
        "media_id": str(media_id),
        "media_type": media_type,
        "season": season,
        "episode": episode,
    }


def _resolve_vidsrc_primary(media_id, media_type="movie", season=None, episode=None):
    """
    Dedicated parserVIDSRC resolver:
    Executes the full 6-hop redirect, API extraction, mirror fallback, pure Python WASM ChaCha20 decryption,
    JWT token generation via generate.php, master playlist variant parsing, and subtitle aggregation.
    """
    global _GLOBAL_VIDSRC_TOKEN
    log_info("=== [LukaConnect] resolve_vsembed called: media_id=%s, type=%s, S=%s, Ep=%s ===", media_id, media_type, season, episode)

    raw_input = str(media_id).strip()
    media_id, media_type, parsed_s, parsed_ep = parse_vsembed_input(
        raw_input, default_type=media_type, default_season=season, default_episode=episode
    )
    if parsed_s is not None:
        season = parsed_s
    if parsed_ep is not None:
        episode = parsed_ep

    type_str = "tv" if media_type == "tv" else "movie"
    log_info("[LukaConnect] Normalized target: media_id=%s, media_type=%s, season=%s, episode=%s", media_id, type_str, season, episode)

    # Determine initial baseUrl
    if raw_input.startswith(("http://", "https://")):
        base_url = raw_input
    else:
        base_url = f"https://vsembed.ru/embed/{type_str}/{media_id}"
        if type_str == "tv" and season and episode:
            base_url += f"/{season}/{episode}"

    # Dedicated engine runs first (supports new /pl/<id> token-signed HLS format)
    log_info("[LukaConnect] Running dedicated LukaConnect resolver pipeline...")
    client = DedicatedHttpClient()
    HTTP_HEADER = client.get_default_header()

    def get_json(u, hdr):
        sts, data_str = client.get_page(u, {"header": hdr, "timeout": 5, "connect_timeout": 3})
        if not sts or not data_str:
            return {}
        try:
            res = json.loads(data_str)
            return res if isinstance(res, dict) else {}
        except Exception:
            return {}

    # Step 1: vs_src.php probe (fast track if direct id)
    landing_url = None
    if not raw_input.startswith(("http://", "https://")):
        vs_src_url = f"https://vsembed.ru/vs_src.php?type={type_str}&id={media_id}"
        if type_str == "tv" and season and episode:
            vs_src_url += f"&season={season}&episode={episode}"
        log_info("[LukaConnect] [STEP 1] Querying vs_src.php: %s", vs_src_url)
        vhdr = dict(HTTP_HEADER)
        vhdr.update({"Referer": base_url, "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"})
        vjs = get_json(vs_src_url, vhdr)
        if vjs.get("src"):
            landing_url = vjs["src"]
            log_info("[LukaConnect] [STEP 1] vs_src.php returned src: %s", landing_url)

    if not landing_url:
        landing_url = base_url

    # Step 2-4: 6-hop redirect loop (detect window.CONFIG, rotating player host, etc.)
    api = ""
    apiToken = ""
    playerOrigin = "https://cloudorchestranova.com"
    url = landing_url
    ref = "https://vsembed.ru/"

    orig_match = re.match(r"(https?://[^/]+)", url)
    if orig_match and "vsembed.ru" not in orig_match.group(1):
        playerOrigin = orig_match.group(1)

    log_info("[LukaConnect] [STEP 2] Entering 6-hop redirect loop from %s (playerOrigin=%s)", url, playerOrigin)
    for _hop in range(6):
        hdr = dict(HTTP_HEADER)
        if ref:
            hdr["Referer"] = ref
        sts, data = client.get_page(url, {"header": hdr, "timeout": 5, "connect_timeout": 3})
        log_info(
            "[LukaConnect] [HOP %d] Request: %s | Referer: %s | Status: %s | Code: %s | Error: %s | Length: %d",
            _hop, url, ref, sts, client.meta.get("status_code"), client.meta.get("error"), len(data)
        )
        if not sts:
            # Retry once with Referer: https://vsembed.ru/ if referrer was rejected
            if ref and ref != "https://vsembed.ru/" and client.meta.get("status_code"):
                log_info("[LukaConnect] [HOP %d] Retrying with generic Referer: https://vsembed.ru/", _hop)
                hdr["Referer"] = "https://vsembed.ru/"
                sts, data = client.get_page(url, {"header": hdr, "timeout": 5, "connect_timeout": 3})
                log_info("[LukaConnect] [HOP %d] Retry Status: %s | Code: %s | Error: %s", _hop, sts, client.meta.get("status_code"), client.meta.get("error"))

            if not sts:
                log_warn("[LukaConnect] [HOP %d] Breaking traversal due to load failure", _hop)
                break

        url = client.meta.get("url", url)
        orig_check = re.match(r"(https?://[^/]+)", url)
        if orig_check and "vsembed.ru" not in orig_check.group(1):
            playerOrigin = orig_check.group(1)

        m = re.search(r"window\.CONFIG\s*=\s*(\{.+?\});", data)
        if m:
            try:
                cfg = json.loads(m.group(1))
            except Exception:
                cfg = {}
            if cfg.get("backupPrimary"):
                log_info("[LukaConnect] [CONFIG] backupPrimary=true detected; skipping primary token retries")
                raise RuntimeError("VidSrc primary in backup mode")
            if orig_check:
                playerOrigin = orig_check.group(1)
            api = cfg.get("api", "")
            apiToken = cfg.get("apiToken") or ""
            if not api and cfg.get("streamBase"):
                api = "%s&season=%s&episode=%s&stream_urls" % (cfg["streamBase"], cfg.get("season") or 1, cfg.get("episode") or 1)
            if api and apiToken and "stream_urls" in api and "api_token=" not in api:
                api += "&api_token=" + urllib.parse.quote(apiToken)
            log_info(
                "[LukaConnect] [CONFIG] Found window.CONFIG on hop %d! playerOrigin=%s, apiTokenLen=%d, api=%s",
                _hop, playerOrigin, len(apiToken), api
            )
            break

        # Also search for apiToken in raw page if window.CONFIG regex did not catch it
        if not apiToken:
            m_tok = re.search(r'["\']apiToken["\']\s*:\s*["\']([^"\']+)["\']', data)
            if m_tok:
                apiToken = m_tok.group(1)
                log_info("[LukaConnect] [CONFIG] Extracted apiToken from HTML: %s...", apiToken[:25])

        nextUrl = ""
        m = re.search(r"window\.CFG\s*=\s*(\{.+?\});", data)
        if m:
            try:
                nextUrl = json.loads(m.group(1)).get("playerUrl", "")
                log_info("[LukaConnect] [CFG] Found playerUrl in window.CFG: %s", nextUrl)
            except Exception:
                nextUrl = ""
        if not nextUrl:
            m = re.search(r'''data-api=['"]([^'"]+)''', data)
            if m:
                jhdr = dict(HTTP_HEADER)
                jhdr.update({"Referer": url, "Accept": "application/json"})
                nextUrl = get_json(urllib.parse.urljoin(url, m.group(1).replace("&amp;", "&")), jhdr).get("src", "")
                log_info("[LukaConnect] [DATA-API] Found nextUrl in data-api: %s", nextUrl)
        if not nextUrl:
            m = re.search(r'''<iframe[^>]+?src=['"]([^'"]+/embed/[^'"]+)''', data)
            if m:
                nextUrl = m.group(1)
                log_info("[LukaConnect] [IFRAME] Found nextUrl in iframe: %s", nextUrl)
        if not nextUrl:
            log_info("[LukaConnect] [HOP %d] No further player redirect found in HTML", _hop)
            break
        ref = url
        url = urllib.parse.urljoin(url, nextUrl.replace("&amp;", "&"))

    # Mirror fallback (e.g. if netembed or parked domain, retry on live vsembed.ru)
    if not api and re.search(r"/embed/(?:movie|tv|tt\d+|\d+)", base_url) and not re.match(r"https?://(?:www\.)?vsembed\.ru/", base_url):
        mirrorUrl = re.sub(r"^https?://[^/]+", "https://vsembed.ru", base_url)
        log_info("[LukaConnect] No player found on %s, trying mirror: %s", base_url, mirrorUrl)
        return _resolve_vidsrc_primary(mirrorUrl, media_type, season, episode)

    # API fallback directly if window.CONFIG was not reached
    if not api:
        log_info("[LukaConnect] Building direct API fallback URL for media_id=%s (playerOrigin=%s)", media_id, playerOrigin)
        api = f"https://data.vidsrc.sh/api.php?type={type_str}&{'imdb' if str(media_id).startswith('tt') else 'tmdb'}={media_id}"
        if type_str == "tv":
            api += f"&season={season or 1}&episode={episode or 1}"
        api += "&stream_urls"
        if apiToken:
            api += "&api_token=" + urllib.parse.quote(apiToken)

    log_info("[LukaConnect] [STEP 5] Querying stream API: %s (Origin/Referer: %s)", api, playerOrigin)
    jhdr = dict(HTTP_HEADER)
    clean_orig = playerOrigin.rstrip("/")
    jhdr.update({"Referer": clean_orig + "/", "Origin": clean_orig, "Accept": "application/json"})
    sts, js_raw = client.get_page(api, {"header": jhdr, "timeout": 5, "connect_timeout": 3})
    log_info(
        "[LukaConnect] [STEP 5] Stream API response: Status=%s, Code=%s, Error=%s, BodyLen=%d, Preview=%r",
        sts, client.meta.get("status_code"), client.meta.get("error"), len(js_raw), js_raw[:150]
    )

    try:
        js = json.loads(js_raw) if sts and js_raw else {}
    except Exception as e:
        log_warn("[LukaConnect] [STEP 5] Failed to parse API JSON: %s", e)
        js = {}

    jdata = js.get("data") or {}
    if not isinstance(jdata, dict):
        jdata = {}

    sub_tracks = []
    resolved_imdb = jdata.get("imdb_id") or js.get("imdb_id") or (media_id if str(media_id).startswith("tt") else "")
    _subs_thread = None
    if resolved_imdb:
        def _subs_worker():
            try:
                extra_subs = fetch_opensubtitles(resolved_imdb, season=season, episode=episode)
                if extra_subs:
                    sub_tracks.extend(extra_subs)
                    log_info("[LukaConnect] [SUBS] Found %d supplementary subtitles", len(extra_subs))
            except Exception:
                pass

        _subs_thread = threading.Thread(target=_subs_worker, daemon=True)
        _subs_thread.start()

    streams = jdata.get("stream_urls") or js.get("stream_urls") or []
    if not isinstance(streams, list) and isinstance(streams, (str, bytes)):
        log_info("[LukaConnect] [STEP 6] Decrypting stream_urls via pure-Python ChaCha20/WASM")
        vs = js.get("vs") or {}
        wasm_url = vs.get("wasm_url")
        log_info("[LukaConnect] [WASM] wasm_url: %s, has_wasm_b64: %s", wasm_url, bool(vs.get("wasm")))
        text = ""
        try:
            if wasm_url:
                w_cache_key = re.sub(r'[&?]_=\d+', '', wasm_url)
                wasm = _WASM_CACHE.get(w_cache_key, b"")
                if wasm:
                    log_info("[LukaConnect] [WASM] Reusing cached wasm binary (%d bytes)", len(wasm))
                else:
                    whdr = {"User-Agent": HTTP_HEADER["User-Agent"], "Accept": "*/*", "Referer": clean_orig + "/", "Origin": clean_orig}
                    sts_w, wasm = client.get_page(wasm_url, {"header": whdr, "return_data": False, "timeout": 5, "connect_timeout": 3})
                    log_info("[LukaConnect] [WASM] Fetched wasm binary: Status=%s, Len=%d", sts_w, len(wasm) if wasm else 0)
                    if not sts_w or not wasm:
                        wasm = b""
                    elif wasm[:2] == b"\x1f\x8b":
                        wasm = zlib.decompress(wasm, 16 + zlib.MAX_WBITS)
                        log_info("[LukaConnect] [WASM] Decompressed gzip wasm: Len=%d", len(wasm))
                    if wasm:
                        _WASM_CACHE[w_cache_key] = wasm
            elif vs.get("wasm"):
                wasm = base64.b64decode(vs["wasm"])
                log_info("[LukaConnect] [WASM] Decoded base64 wasm: Len=%d", len(wasm))
            else:
                wasm = b""

            if wasm:
                text = wasmDecrypt(wasm, streams)
                log_info("[LukaConnect] [WASM] wasmDecrypt finished successfully: %d characters decrypted", len(text))
            else:
                log_error("[LukaConnect] [WASM] WASM binary data is empty; cannot decrypt stream_urls!")
        except Exception as e:
            log_exception("WASM decryption exception: %s", e)

        streams = [x.strip() for x in text.split("\n") if x.strip().startswith("http")]

    if not streams:
        log_error("[LukaConnect] No streams resolved for %s (API code=%s, error=%s)", media_id, client.meta.get("status_code"), client.meta.get("error"))
        raise ValueError("No video stream servers available for this title.")

    log_info("[LukaConnect] [STREAMS] Resolved %d stream URLs:", len(streams))
    for s_idx, s_url in enumerate(streams):
        log_info("  [%d] %s", s_idx + 1, s_url)

    # Subtitles from API response (preserve sub_tracks object filled by background thread)
    for sub in (js.get("default_subs") or jdata.get("default_subs") or []):
        if isinstance(sub, dict) and sub.get("url"):
            lang = sub.get("code") or sub.get("lang") or sub.get("label") or "und"
            sub_tracks.append({
                "language": lang[:3].lower(),
                "name": sub.get("label") or sub.get("lang") or lang,
                "url": sub["url"],
                "format": "vtt" if ".vtt" in sub["url"] else "srt"
            })
    log_info("[LukaConnect] [SUBS] Extracted %d subtitles from stream payload", len(sub_tracks))

    # Step 7: Playback token acquisition via generate.php
    def token_claims(tk):
        try:
            pl = tk.split(".")[1]
            c = json.loads(base64.urlsafe_b64decode(pl + "=" * (-len(pl) % 4)).decode("utf-8"))
            return c if isinstance(c, dict) else {}
        except Exception:
            return {}

    def token_exp(tk):
        try:
            return int(token_claims(tk).get("exp", 0))
        except Exception:
            return 0

    origins = []
    for surl in streams:
        orig = re.match(r"(https?://[^/]+)", surl)
        if orig and orig.group(1) not in origins:
            origins.append(orig.group(1))

    log_info("[LukaConnect] [TOKEN] Candidate CDN origins for generate.php: %s", origins)

    dead_origins = set()

    def get_token():
        global _GLOBAL_VIDSRC_TOKEN
        query = "?api_token=" + urllib.parse.quote(apiToken) if apiToken else ""
        thdr = dict(HTTP_HEADER)
        clean_p_orig = playerOrigin.rstrip("/")
        thdr.update({"Referer": clean_p_orig + "/", "Origin": clean_p_orig})

        for origin in origins:
            gen_url = origin + "/generate.php" + query
            log_info("[LukaConnect] [TOKEN] Requesting %s (Referer=%s, Origin=%s)", gen_url, clean_p_orig + "/", clean_p_orig)
            sts, data = client.get_page(gen_url, {"header": thdr, "timeout": 4, "connect_timeout": 3})
            data = data.strip() if sts else ""
            log_info(
                "[LukaConnect] [TOKEN] generate.php response from %s: Status=%s, Code=%s, Error=%s, BodyLen=%d, Preview=%r",
                origin, sts, client.meta.get("status_code"), client.meta.get("error"), len(data), data[:120]
            )
            if not sts and client.meta.get("status_code") is None:
                dead_origins.add(origin)
                log_warn("[LukaConnect] [TOKEN] Marking unreachable/hanging CDN origin %s as dead", origin)
                continue
            raw_token = ""
            if data[:1] in ("{", "["):
                try:
                    tj = json.loads(data)
                    if isinstance(tj, dict):
                        raw_token = tj.get("token") or tj.get("data") or tj.get("string") or tj.get("result") or ""
                    elif isinstance(tj, str):
                        raw_token = tj
                except Exception:
                    raw_token = ""
            else:
                raw_token = data

            raw_token = raw_token.strip(' \t\r\n\'"')
            m_jwt = re.search(r'([\w\-]+\.[\w\-]+\.[\w\-]+)', raw_token)
            if m_jwt:
                tk_candidate = m_jwt.group(1)
                claims = token_claims(tk_candidate)
                exp_val = token_exp(tk_candidate) or (time.time() + 3600)
                _GLOBAL_VIDSRC_TOKEN = (tk_candidate, exp_val)
                log_info(
                    "[LukaConnect] [TOKEN] SUCCESS! Acquired JWT token from %s (exp=%s, ip_cidr=%s): %s...",
                    origin, claims.get("exp"), claims.get("ip_cidr"), tk_candidate[:25]
                )
                return tk_candidate
            else:
                log_warn("[LukaConnect] [TOKEN] No valid JWT pattern found in generate.php response from %s: %r", origin, data[:120])
        return ""

    cached = _GLOBAL_VIDSRC_TOKEN
    tk = cached[0] if cached and cached[1] > time.time() + 600 else ""
    if not tk:
        log_info("[LukaConnect] [TOKEN] No cached token available; fetching fresh token via generate.php...")
        tk = get_token()
    else:
        log_info("[LukaConnect] [TOKEN] Reusing valid cached playback token (expires in %d s)", int(cached[1] - time.time()))

    if not tk:
        log_error("[LukaConnect] [TOKEN] FAILED to acquire playback token from any CDN host via generate.php!")
    else:
        claims = token_claims(tk)
        log_info("[LukaConnect] [TOKEN] Active playback token: %s... (ip_cidr: %s)", tk[:25], claims.get("ip_cidr"))

    # Step 8: Sign streams with playback token
    playable_streams = []
    for surl in streams:
        if tk:
            surl = surl.replace("__TOKEN__", tk) if "__TOKEN__" in surl else surl + ("&" if "?" in surl else "?") + "token=" + tk
        playable_streams.append(surl)

    primary_master = playable_streams[0] if playable_streams else ""
    log_info("[LukaConnect] [PLAY] Primary master stream URL: %s", primary_master)

    # Step 9: Fetch and parse quality variants from master HLS playlist
    # Note: vidsrc/vsembed URLs use /pl/<id>?token=... (no .m3u8 extension)
    variants = []
    primary_master_m3u8 = ""
    clean_p_orig = playerOrigin.rstrip("/")
    mhdr = dict(HTTP_HEADER)
    mhdr.update({"Referer": clean_p_orig + "/", "Origin": clean_p_orig})

    for srv_idx, candidate_url in enumerate(playable_streams):
        orig_m = re.match(r"(https?://[^/]+)", candidate_url)
        if orig_m and orig_m.group(1) in dead_origins:
            log_info("[LukaConnect] [M3U8] Skipping dead CDN origin %s (server %d/%d)", orig_m.group(1), srv_idx + 1, len(playable_streams))
            continue
        log_info("[LukaConnect] [M3U8] Fetching master playlist (server %d/%d): %s", srv_idx + 1, len(playable_streams), candidate_url)
        sts, m3u8_text = client.get_page(candidate_url, {"header": mhdr, "timeout": 5, "connect_timeout": 3})
        log_info(
            "[LukaConnect] [M3U8] Playlist response: Status=%s, Code=%s, Error=%s, ContentLen=%d, Preview=%r",
            sts, client.meta.get("status_code"), client.meta.get("error"), len(m3u8_text), m3u8_text[:160]
        )
        if sts and m3u8_text and "#EXTM3U" in m3u8_text:
            primary_master = candidate_url
            primary_master_m3u8 = m3u8_text
            variants = parse_master_m3u8(primary_master, m3u8_text, token=tk)
            log_info("[LukaConnect] [M3U8] Parsed %d quality variants from server %d", len(variants), srv_idx + 1)
            break

    if not variants:
        client.close()
        raise RuntimeError("VidSrc (Primary) CDN unreachable or returned no working HLS playlist")

    # Log all variants
    log_info("[LukaConnect] [VARIANTS] Final playable variants count: %d", len(variants))
    for v_idx, v in enumerate(variants):
        log_info("  [%d] Label: %-30s | Res: %-10s | BW: %-10s | URL: %s", v_idx + 1, v["label"], v["resolution"], v["bandwidth_str"], v["url"][:90] + "...")

    title = jdata.get("title") or js.get("title") or f"LukaConnect ({media_id})"
    backdrop = jdata.get("backdrop") or js.get("backdrop") or ""

    clean_p_orig = playerOrigin.rstrip("/")
    client.close()
    result_data = {
        "title": title,
        "imdb_id": resolved_imdb,
        "backdrop": backdrop,
        "master_url": primary_master,
        "master_m3u8": primary_master_m3u8,
        "token": tk,
        "variants": variants,
        "subtitles": sub_tracks,
        "file_name": f"{title}.mp4",
        "all_stream_servers": playable_streams,
        "server_id": "vidsrc",
        "server_name": "VidSrc (Primary)",
        "media_id": str(media_id),
        "media_type": media_type,
        "season": season,
        "episode": episode,
        "headers": {
            "User-Agent": HTTP_HEADER["User-Agent"],
            "Referer": clean_p_orig + "/",
            "Origin": clean_p_orig
        }
    }
    log_info("[LukaConnect] === _resolve_vidsrc_primary completed successfully for %s! ===", title)
    return result_data


def _resolve_nxsha_server_for_lang(media_id, media_type="movie", season=None, episode=None, target_lang=""):
    """
    Probes Nxsha hosting sites when user explicitly prefers a dubbed language
    not present on the fast primary stream. Returns None cleanly if no host matches.
    """
    pl = str(target_lang or "").strip().lower()
    kws = _LANG_KEYWORD_MAP.get(pl, ())
    if not kws:
        return None
    try:
        ready_hosts = scan_nxsha_hosts(
            media_id,
            media_type=media_type,
            season=season,
            episode=episode,
            preferred_lang=pl,
            max_hosts=6,
            max_workers=6,
        )
    except Exception as e:
        log_warn("[LukaConnect] [AUDIO] Nxsha language scan failed for %s: %s", pl, e)
        return None

    for host_entry in (ready_hosts or []):
        sources = host_entry.get("sources") or []
        matching_srcs = [
            s for s in sources
            if any(k in str(s.get("label") or s.get("quality") or "").lower() for k in kws)
        ]
        if matching_srcs:
            log_info("[LukaConnect] [AUDIO] Found Nxsha host '%s' matching preferred audio '%s'", host_entry.get("name"), pl)
            return _build_nxsha_stream_data(
                host_entry,
                media_id,
                media_type,
                season,
                episode,
                server_id=f"nx_{pl}" if f"nx_{pl}" in NXSHA_SERVERS else "nxsha",
                all_ready_hosts=ready_hosts,
                preferred_lang=pl,
            )
    return None


def resolve_vsembed(media_id, media_type="movie", season=None, episode=None, server=None, host=None, audio_lang=None):
    """
    Fast browser-parity stream resolver for LukaConnect.
    Prioritizes VidSrc (Primary) & Vidspark (Nova) concurrently with silent
    failover and honors preferred audio language (falling back to stream default).
    """
    requested = str(server or "auto").strip().lower() or "auto"
    if isinstance(host, str) and host.strip().lower() in ("", "auto"):
        host = None
    target_audio = str(audio_lang if audio_lang is not None else get_audio_lang() or "en").strip().lower() or "en"

    def _finalize(res):
        if isinstance(res, dict):
            res["audio_lang"] = target_audio
        return res

    if str(media_id).strip().startswith(("http://", "https://")) and requested == "auto":
        requested = "vidsrc"

    if host and requested not in NXSHA_SERVERS:
        requested = "hotstar"

    if requested == "vidsrc":
        res = _resolve_vidsrc_primary(media_id, media_type=media_type, season=season, episode=episode)
        res["requested_server"] = "vidsrc"
        return _finalize(res)

    if requested in VIDSPARK_SERVERS:
        res = _resolve_vidspark_server(media_id, media_type=media_type, season=season, episode=episode, server_id=requested)
        res["requested_server"] = requested
        return _finalize(res)

    if requested in NXSHA_SERVERS:
        res = _resolve_nxsha_server(media_id, media_type=media_type, season=season, episode=episode, server_id=requested, host=host)
        res["requested_server"] = requested
        return _finalize(res)

    errors = []
    race_servers = ("vidsrc", "nova")
    race_queue = queue.Queue()

    def _race_worker(srv_id):
        try:
            if srv_id == "vidsrc":
                r = _resolve_vidsrc_primary(media_id, media_type=media_type, season=season, episode=episode)
            else:
                r = _resolve_vidspark_server(media_id, media_type=media_type, season=season, episode=episode, server_id=srv_id)
            race_queue.put(("ok", srv_id, r))
        except Exception as exc:
            race_queue.put(("err", srv_id, str(exc)))

    for srv_id in race_servers:
        threading.Thread(target=_race_worker, args=(srv_id,), daemon=True).start()

    winner = None
    for _ in range(len(race_servers)):
        status, srv_id, payload = race_queue.get()
        if status == "ok":
            payload["requested_server"] = "auto"
            winner = payload
            break
        log_warn("[LukaConnect] [AUTO] Server '%s' failed: %s", srv_id, payload)
        errors.append(f"{srv_id}: {payload}")

    if winner is not None:
        if (
            target_audio != "en"
            and target_audio in _LANG_KEYWORD_MAP
            and not _m3u8_has_audio_lang(winner.get("master_m3u8", ""), target_audio)
        ):
            dub_res = _resolve_nxsha_server_for_lang(
                media_id,
                media_type=media_type,
                season=season,
                episode=episode,
                target_lang=target_audio,
            )
            if dub_res:
                dub_res["requested_server"] = "auto"
                return _finalize(dub_res)
        return _finalize(winner)

    for srv_id in _AUTO_SERVER_ORDER:
        if srv_id in race_servers:
            continue
        try:
            if srv_id in NXSHA_SERVERS:
                res = _resolve_nxsha_server(media_id, media_type=media_type, season=season, episode=episode, server_id=srv_id)
            else:
                res = _resolve_vidspark_server(media_id, media_type=media_type, season=season, episode=episode, server_id=srv_id)
            res["requested_server"] = "auto"
            return _finalize(res)
        except Exception as e:
            log_warn("[LukaConnect] [AUTO] Server '%s' failed: %s", srv_id, e)
            errors.append(f"{srv_id}: {e}")

    raise RuntimeError("No working stream server available right now.\n" + "\n".join(errors[:3]))
