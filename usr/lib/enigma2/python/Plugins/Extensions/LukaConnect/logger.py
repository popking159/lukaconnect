# -*- coding: utf-8 -*-
"""
logger.py - Centralized logging module for LukaConnect.
Controls debug output to console and writes to /tmp/lukaconnect.log.
Controlled by the DEBUG toggle (set DEBUG = False before packaging the IPK).
"""

import os
import sys
import time
import traceback

# Set DEBUG = True for development / troubleshooting; set to False before building IPK.
DEBUG = True

LOG_FILE = "/tmp/lukaconnect.log" if os.name != "nt" else os.path.join(os.environ.get("TEMP", "C:\\tmp"), "lukaconnect.log")


def log(msg, *args, level="INFO"):
    """
    Writes formatted message to stdout and appends to LOG_FILE when DEBUG is True.
    Always logs ERROR and CRITICAL levels even when DEBUG is False.
    """
    is_err = level in ("ERROR", "CRITICAL", "EXCEPTION")
    if not DEBUG and not is_err:
        return

    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    formatted_msg = str(msg)
    if args:
        try:
            formatted_msg = formatted_msg % args
        except Exception:
            formatted_msg = f"{formatted_msg} {' '.join(str(a) for a in args)}"

    line = f"[{timestamp}] [LukaConnect] [{level}] {formatted_msg}\n"

    # Console output
    try:
        sys.stdout.write(line)
        sys.stdout.flush()
    except Exception:
        pass

    # File output in /tmp/lukaconnect.log
    try:
        log_dir = os.path.dirname(LOG_FILE)
        if log_dir and not os.path.exists(log_dir):
            os.makedirs(log_dir)
        with open(LOG_FILE, "a", encoding="utf-8", errors="replace") as f:
            f.write(line)
    except Exception:
        pass


def log_debug(msg, *args):
    log(msg, *args, level="DEBUG")


def log_info(msg, *args):
    log(msg, *args, level="INFO")


def log_warn(msg, *args):
    log(msg, *args, level="WARNING")


def log_error(msg, *args):
    log(msg, *args, level="ERROR")


def log_exception(msg=""):
    exc_text = traceback.format_exc()
    if msg:
        log(f"{msg}\n{exc_text}", level="EXCEPTION")
    else:
        log(exc_text, level="EXCEPTION")
