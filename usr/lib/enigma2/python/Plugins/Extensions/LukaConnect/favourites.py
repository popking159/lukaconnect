# -*- coding: utf-8 -*-
"""
favourites.py - Persistent Favourites storage for LukaConnect.
Saves and loads favourite movies & TV series as JSON in /etc/enigma2/lukaconnect/favourites.json.
"""

import json
import os

FAV_DIR = "/etc/enigma2/lukaconnect" if os.name != "nt" else os.path.join(
    os.environ.get("TEMP", "C:\\tmp"), "lukaconnect"
)
FAV_FILE = os.path.join(FAV_DIR, "favourites.json")


def _norm_key(media_id, media_type):
    return (str(media_id or "").strip(), str(media_type or "movie").strip().lower())


def load_favourites():
    """Returns the list of saved favourite item dicts."""
    if not os.path.exists(FAV_FILE):
        return []
    try:
        with open(FAV_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [it for it in data if isinstance(it, dict) and it.get("id")]
    except Exception as e:
        print("[LukaConnect] Error loading favourites:", e)
    return []


def save_favourites(items):
    """Writes the list of favourite item dicts to /etc/enigma2/lukaconnect/favourites.json."""
    try:
        if not os.path.exists(FAV_DIR):
            os.makedirs(FAV_DIR, exist_ok=True)
        with open(FAV_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print("[LukaConnect] Error saving favourites:", e)
        return False


def is_favourite(media_id, media_type="movie"):
    target = _norm_key(media_id, media_type)
    for it in load_favourites():
        if _norm_key(it.get("id"), it.get("media_type", "movie")) == target:
            return True
    return False


def add_favourite(item):
    """Adds an item to favourites (at the top) if not already present. Returns True if added."""
    if not isinstance(item, dict) or not item.get("id"):
        return False
    items = load_favourites()
    target = _norm_key(item.get("id"), item.get("media_type", "movie"))
    for it in items:
        if _norm_key(it.get("id"), it.get("media_type", "movie")) == target:
            return False
    entry = {
        "id": item.get("id"),
        "media_type": item.get("media_type", "movie"),
        "title": item.get("title", "Unknown"),
        "year": item.get("year", ""),
        "rating": item.get("rating", ""),
        "overview": item.get("overview", ""),
        "poster_url": item.get("poster_url") or item.get("poster") or "",
        "backdrop_url": item.get("backdrop_url") or item.get("backdrop") or "",
    }
    items.insert(0, entry)
    return save_favourites(items)


def remove_favourite(media_id, media_type="movie"):
    """Removes an item from favourites. Returns True if removed."""
    items = load_favourites()
    target = _norm_key(media_id, media_type)
    new_items = [
        it for it in items
        if _norm_key(it.get("id"), it.get("media_type", "movie")) != target
    ]
    if len(new_items) == len(items):
        return False
    return save_favourites(new_items)


def toggle_favourite(item):
    """Toggles an item in favourites. Returns True if now in favourites, False if removed."""
    if not isinstance(item, dict) or not item.get("id"):
        return False
    mid = item.get("id")
    mtype = item.get("media_type", "movie")
    if is_favourite(mid, mtype):
        remove_favourite(mid, mtype)
        return False
    add_favourite(item)
    return True
