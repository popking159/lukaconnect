# -*- coding: utf-8 -*-
import os
import ssl
import hashlib
import threading
import urllib.request

CACHE_DIR = "/tmp/lukaconnect_cache"
try:
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR)
except Exception:
    pass

try:
    _SSL_CTX = ssl.create_default_context()
    _SSL_CTX.check_hostname = False
    _SSL_CTX.verify_mode = ssl.CERT_NONE
except Exception:
    _SSL_CTX = None


def get_cache_path(url):
    if not url:
        return ""
    ext = os.path.splitext(url.split("?")[0])[1] or ".jpg"
    h = hashlib.md5(url.encode("utf-8")).hexdigest()
    return os.path.join(CACHE_DIR, f"{h}{ext}")


def download_image_async(url, callback=None):
    """Downloads image to CACHE_DIR and calls callback(path) on finish."""
    if not url:
        if callback:
            callback(None)
        return

    path = get_cache_path(url)
    if os.path.exists(path) and os.path.getsize(path) > 100:
        if callback:
            callback(path)
        return

    def _worker():
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0"})
            kwargs = {"timeout": 8}
            if _SSL_CTX:
                kwargs["context"] = _SSL_CTX
            with urllib.request.urlopen(req, **kwargs) as resp:
                data = resp.read()
                if len(data) > 100:
                    with open(path, "wb") as f:
                        f.write(data)
                    if callback:
                        try:
                            from twisted.internet import reactor  # type: ignore
                            reactor.callFromThread(callback, path)
                        except Exception:
                            callback(path)
                    return
        except Exception:
            pass
        if callback:
            try:
                from twisted.internet import reactor  # type: ignore
                reactor.callFromThread(callback, None)
            except Exception:
                callback(None)

    t = threading.Thread(target=_worker)
    t.daemon = True
    t.start()
