# -*- coding: utf-8 -*-
"""
tmdb_imdb.py - TMDb & IMDb API queries, title cleaning, and EPG helper for LukaConnect.
"""

import re
import ssl
import json
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

TMDB_API_KEY = "16c7b58c83085d17a3feb9f865339472"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/"

# Iconic 90s Hollywood Superstars Collection (name, TMDb person_id, signature tagline)
SUPERSTARS_90S = [
    ("Tom Cruise", 500, "Mission: Impossible, Jerry Maguire, A Few Good Men, Eyes Wide Shut"),
    ("Sandra Bullock", 18277, "Speed, While You Were Sleeping, The Net, Practical Magic"),
    ("Tom Hanks", 31, "Forrest Gump, Saving Private Ryan, Apollo 13, The Green Mile"),
    ("Brad Pitt", 287, "Se7en, Fight Club, 12 Monkeys, Legends of the Fall"),
    ("Leonardo DiCaprio", 6193, "Titanic, Romeo + Juliet, What's Eating Gilbert Grape"),
    ("Keanu Reeves", 6384, "The Matrix, Speed, Point Break, The Devil's Advocate"),
    ("Will Smith", 2888, "Independence Day, Men in Black, Bad Boys, Enemy of the State"),
    ("Julia Roberts", 1204, "Pretty Woman, Notting Hill, My Best Friend's Wedding, Pelican Brief"),
    ("Johnny Depp", 85, "Edward Scissorhands, Donnie Brasco, Sleepy Hollow, Fear and Loathing"),
    ("Bruce Willis", 62, "Pulp Fiction, The Sixth Sense, Die Hard with a Vengeance, Armageddon"),
    ("Arnold Schwarzenegger", 1100, "Terminator 2, True Lies, Total Recall, Eraser"),
    ("Sylvester Stallone", 16483, "Cliffhanger, Demolition Man, Daylight, Cop Land"),
    ("Nicolas Cage", 2963, "The Rock, Con Air, Face/Off, Leaving Las Vegas"),
    ("Jim Carrey", 206, "The Mask, Ace Ventura, Dumb and Dumber, The Truman Show"),
    ("Denzel Washington", 5292, "Malcolm X, Philadelphia, Crimson Tide, The Bone Collector"),
    ("Morgan Freeman", 192, "The Shawshank Redemption, Se7en, Unforgiven, Deep Impact"),
    ("Harrison Ford", 3, "The Fugitive, Air Force One, Clear and Present Danger, Patriot Games"),
    ("Mel Gibson", 2461, "Braveheart, Lethal Weapon 3 & 4, Ransom, Payback"),
    ("Robert De Niro", 380, "Goodfellas, Heat, Casino, Cape Fear"),
    ("Al Pacino", 1158, "Scent of a Woman, Heat, Carlito's Way, The Devil's Advocate"),
    ("Samuel L. Jackson", 2231, "Pulp Fiction, Jackie Brown, A Time to Kill, The Negotiator"),
    ("Matt Damon", 1892, "Good Will Hunting, Saving Private Ryan, Rounders, Talented Mr. Ripley"),
    ("Nicole Kidman", 2227, "Days of Thunder, Far and Away, To Die For, Eyes Wide Shut"),
    ("Demi Moore", 3416, "Ghost, A Few Good Men, Indecent Proposal, G.I. Jane"),
    ("Jean-Claude Van Damme", 15111, "Universal Soldier, Hard Target, Timecop, Sudden Death"),
    ("Jackie Chan", 18897, "Rumble in the Bronx, Rush Hour, Drunken Master II, Police Story 3"),
    ("Robin Williams", 2157, "Mrs. Doubtfire, Jumanji, Good Will Hunting, Hook"),
    ("Meg Ryan", 5344, "Sleepless in Seattle, You've Got Mail, City of Angels, French Kiss"),
    ("Sean Connery", 738, "The Rock, The Hunt for Red October, Entrapment, Dragonheart"),
    ("Tommy Lee Jones", 2176, "The Fugitive, Men in Black, U.S. Marshals, Double Jeopardy"),
    ("Sharon Stone", 4430, "Basic Instinct, Casino, Total Recall, The Quick and the Dead"),
]

# Best Iconic Movie Franchises / Collections (name, TMDb collection_id, description)
BEST_MOVIE_COLLECTIONS = [
    ("Mission: Impossible Collection", 87359, "Ethan Hunt's iconic high-stakes espionage & action saga."),
    ("Lethal Weapon Collection", 945, "Martin Riggs & Roger Murtaugh's legendary buddy-cop action series."),
    ("The Matrix Collection", 2344, "Neo's mind-bending sci-fi action journey beyond the Matrix."),
    ("Home Alone Collection", 9888, "Classic holiday family comedy adventures & hilarious traps."),
    ("James Bond (007) Collection", 645, "The complete 007 secret agent spy film franchise."),
    ("The Godfather Collection", 230, "Francis Ford Coppola's masterpiece Corleone crime saga."),
    ("The Lord of the Rings Collection", 119, "Epic Middle-earth fantasy trilogy of the One Ring."),
    ("The Hobbit Collection", 121938, "Bilbo Baggins' epic quest to reclaim the Lonely Mountain."),
    ("Harry Potter Collection", 1241, "The magical wizarding world saga at Hogwarts."),
    ("Star Wars Collection", 10, "The legendary space opera from a galaxy far, far away."),
    ("Jurassic Park Collection", 328, "Dinosaurs brought back to life in thrilling adventure classics."),
    ("Indiana Jones Collection", 84, "Globe-trotting archaeological action adventures."),
    ("Die Hard Collection", 1570, "John McClane's explosive action-thriller series."),
    ("The Terminator Collection", 528, "Sci-fi time-travel war against Skynet and the machines."),
    ("Rocky Collection", 1575, "The inspiring underdog boxing saga of Rocky Balboa."),
    ("Rambo Collection", 5039, "John Rambo's iconic one-man-army action films."),
    ("Back to the Future Collection", 264, "Marty McFly & Doc Brown's beloved time-travel trilogy."),
    ("Fast & Furious Collection", 9485, "High-octane street racing, heists, and family action."),
    ("John Wick Collection", 404609, "Relentless neon-lit assassin action-thriller franchise."),
    ("Pirates of the Caribbean Collection", 295, "Captain Jack Sparrow's swashbuckling high-seas adventures."),
    ("The Dark Knight Collection", 263, "Christopher Nolan's acclaimed Batman trilogy."),
    ("The Avengers Collection", 86311, "Earth's Mightiest Heroes unite in blockbuster epics."),
    ("Jason Bourne Collection", 31562, "Gritty globe-trotting espionage & hand-to-hand action."),
    ("Men in Black Collection", 86055, "Secret agents policing extraterrestrial life on Earth."),
    ("Bad Boys Collection", 14890, "Miami detectives Mike Lowrey & Marcus Burnett in action."),
    ("Rush Hour Collection", 90863, "Jackie Chan & Chris Tucker's hilarious martial-arts buddy comedies."),
    ("The Hunger Games Collection", 131635, "Katniss Everdeen's dystopian survival & rebellion saga."),
    ("Ocean's Collection", 304, "Danny Ocean's stylish, star-studded casino heist trilogy."),
    ("The Mummy Collection", 1733, "Action-packed ancient Egyptian tomb-raiding adventures."),
    ("Toy Story Collection", 10194, "Pixar's beloved animated adventures of Woody & Buzz."),
]


def get_collection_movies(collection_id, collection_name=""):
    """Fetches all movies in a TMDb Collection sorted chronologically by release date."""
    results = []
    try:
        url = (
            f"https://api.themoviedb.org/3/collection/{collection_id}"
            f"?api_key={TMDB_API_KEY}&language=en-US"
        )
        data = _http_get_json(url, timeout=10)
        parts = data.get("parts") or []
        parts.sort(key=lambda m: str(m.get("release_date") or "9999-99-99"))
        for m in parts:
            mid = m.get("id")
            if not mid:
                continue
            title = m.get("title") or m.get("original_title") or "Unknown"
            year = str(m.get("release_date") or "")[:4]
            rating = round(float(m.get("vote_average") or 0), 1)
            results.append({
                "id": mid,
                "media_type": "movie",
                "title": title,
                "year": year,
                "rating": f"{rating}/10" if rating else "N/A",
                "overview": m.get("overview") or "",
                "poster_url": f"{TMDB_IMAGE_BASE}w500{m['poster_path']}" if m.get("poster_path") else "",
                "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{m['backdrop_path']}" if m.get("backdrop_path") else "",
            })
    except Exception as e:
        print(f"[LukaConnect] Collection fetch error ({collection_name}):", e)
    return results


def get_imdb_top_250(limit=250):
    """
    Fetches the Top 250 highest-rated movies from TMDb (/movie/top_rated, 13 pages)
    in parallel for fast loading (~1-2 seconds).
    """
    pages_needed = max(1, (limit + 19) // 20)

    def _fetch_page(page_num):
        url = (
            f"https://api.themoviedb.org/3/movie/top_rated"
            f"?api_key={TMDB_API_KEY}&language=en-US&page={page_num}"
        )
        try:
            data = _http_get_json(url, timeout=8)
            return page_num, data.get("results") or []
        except Exception:
            return page_num, []

    page_results = {}
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for p_num, items in pool.map(_fetch_page, range(1, pages_needed + 1)):
                page_results[p_num] = items
    except Exception:
        for p_num in range(1, pages_needed + 1):
            _, items = _fetch_page(p_num)
            page_results[p_num] = items

    results = []
    seen_ids = set()
    for p_num in range(1, pages_needed + 1):
        for m in page_results.get(p_num, []):
            mid = m.get("id")
            if not mid or mid in seen_ids:
                continue
            seen_ids.add(mid)
            title = m.get("title") or m.get("original_title") or "Unknown"
            year = str(m.get("release_date") or "")[:4]
            rating = round(float(m.get("vote_average") or 0), 1)
            results.append({
                "id": mid,
                "media_type": "movie",
                "title": title,
                "year": year,
                "rating": f"{rating}/10" if rating else "N/A",
                "overview": m.get("overview") or "",
                "poster_url": f"{TMDB_IMAGE_BASE}w500{m['poster_path']}" if m.get("poster_path") else "",
                "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{m['backdrop_path']}" if m.get("backdrop_path") else "",
            })
            if len(results) >= limit:
                return results
    return results


def get_star_movies(person_id, star_name="", limit=40):
    """Fetches a superstar's movie collection from TMDb sorted by popularity & votes."""
    results = []
    try:
        url = (
            f"https://api.themoviedb.org/3/person/{person_id}/movie_credits"
            f"?api_key={TMDB_API_KEY}&language=en-US"
        )
        data = _http_get_json(url, timeout=10)
        cast = data.get("cast") or []
        seen_ids = set()
        # Sort by vote_count & popularity so iconic movies appear first
        cast.sort(
            key=lambda m: ((m.get("vote_count") or 0) * 0.6 + (m.get("popularity") or 0) * 10),
            reverse=True,
        )
        for m in cast:
            mid = m.get("id")
            if not mid or mid in seen_ids:
                continue
            # Skip documentaries / talk shows / unreleased items without poster
            genre_ids = m.get("genre_ids") or []
            if 99 in genre_ids:
                continue
            if not m.get("poster_path") or not m.get("release_date"):
                continue
            seen_ids.add(mid)
            title = m.get("title") or m.get("original_title") or "Unknown"
            year = str(m.get("release_date") or "")[:4]
            rating = round(float(m.get("vote_average") or 0), 1)
            results.append({
                "id": mid,
                "media_type": "movie",
                "title": title,
                "year": year,
                "rating": f"{rating}/10" if rating else "N/A",
                "overview": m.get("overview") or "",
                "poster_url": f"{TMDB_IMAGE_BASE}w500{m['poster_path']}",
                "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{m['backdrop_path']}" if m.get("backdrop_path") else "",
            })
            if len(results) >= limit:
                break
    except Exception as e:
        print(f"[LukaConnect] Star movies fetch error ({star_name}):", e)
    return results

try:
    _SSL_CTX = ssl.create_default_context()
    _SSL_CTX.check_hostname = False
    _SSL_CTX.verify_mode = ssl.CERT_NONE
except Exception:
    _SSL_CTX = None

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json"
}


def _http_get_json(url, timeout=10):
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    kwargs = {"timeout": timeout}
    if _SSL_CTX:
        kwargs["context"] = _SSL_CTX
    with urllib.request.urlopen(req, **kwargs) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def get_tmdb_logo_url(media_id, media_type="movie"):
    """Fetches the best English/neutral transparent PNG logo URL from TMDb."""
    if not media_id:
        return ""
    try:
        mtype = "tv" if str(media_type).lower() in ("tv", "series", "show") else "movie"
        tmdb_id = str(media_id).strip()
        if tmdb_id.startswith("tt"):
            find_url = f"https://api.themoviedb.org/3/find/{tmdb_id}?api_key={TMDB_API_KEY}&external_source=imdb_id"
            find_data = _http_get_json(find_url, timeout=6)
            bucket = "tv_results" if mtype == "tv" else "movie_results"
            hits = find_data.get(bucket) or find_data.get("movie_results") or find_data.get("tv_results") or []
            if not hits:
                return ""
            tmdb_id = str(hits[0].get("id") or "")
            if not tmdb_id:
                return ""

        img_url = (
            f"https://api.themoviedb.org/3/{mtype}/{tmdb_id}/images"
            f"?api_key={TMDB_API_KEY}&include_image_language=en,null"
        )
        data = _http_get_json(img_url, timeout=6)
        logos = data.get("logos") or []
        if not logos:
            return ""

        # Prefer English PNG logos with highest vote_average
        png_logos = [lg for lg in logos if str(lg.get("file_path", "")).lower().endswith(".png")]
        pool = png_logos or logos
        en_pool = [lg for lg in pool if lg.get("iso_639_1") == "en"]
        chosen = sorted(
            en_pool or pool,
            key=lambda x: (x.get("vote_average") or 0, x.get("width") or 0),
            reverse=True,
        )[0]
        fp = chosen.get("file_path")
        if fp:
            return f"{TMDB_IMAGE_BASE}w500{fp}"
    except Exception as e:
        print("[LukaConnect] TMDb logo fetch error:", e)
    return ""


def get_tmdb_backdrop_url(media_id, media_type="movie"):
    """Fetches a w1280 backdrop URL from TMDb for a movie or TV show (handles tt... IMDb IDs)."""
    if not media_id:
        return ""
    try:
        mtype = "tv" if str(media_type).lower() in ("tv", "series", "show") else "movie"
        tmdb_id = str(media_id).strip()
        if tmdb_id.startswith("tt"):
            find_url = f"https://api.themoviedb.org/3/find/{tmdb_id}?api_key={TMDB_API_KEY}&external_source=imdb_id"
            find_data = _http_get_json(find_url, timeout=6)
            bucket = "tv_results" if mtype == "tv" else "movie_results"
            hits = find_data.get(bucket) or find_data.get("movie_results") or find_data.get("tv_results") or []
            if not hits:
                return ""
            tmdb_id = str(hits[0].get("id") or "")
            if not tmdb_id:
                return ""

        det_url = f"https://api.themoviedb.org/3/{mtype}/{tmdb_id}?api_key={TMDB_API_KEY}"
        data = _http_get_json(det_url, timeout=6)
        bp = data.get("backdrop_path")
        if bp:
            return f"{TMDB_IMAGE_BASE}w1280{bp}"
    except Exception as e:
        print("[LukaConnect] TMDb backdrop fetch error:", e)
    return ""


def clean_title_for_search(raw_title):
    """
    Cleans raw title / EPG event name from broadcast noise:
    e.g. "Action Movie (2021) [1080p] [HD]" -> "Action Movie"
    """
    if not raw_title:
        return ""
    t = str(raw_title)

    # Remove brackets and parentheses content like (1999), [HD], [1080p]
    t = re.sub(r'\[.*?\]', ' ', t)
    t = re.sub(r'\(.*?\)', ' ', t)

    # Common E2 / broadcast tags
    tags = [
        r'\b1080[pi]\b', r'\b720p\b', r'\b480p\b', r'\b2160p\b', r'\b4k\b', r'\buhd\b', r'\bfhd\b',
        r'\bhd\b', r'\bhdtv\b', r'\bweb-?dl\b', r'\bbluray\b', r'\bbrrip\b', r'\bdvdrip\b',
        r'\bx264\b', r'\bx265\b', r'\bhevc\b', r'\baac\b', r'\bac3\b', r'\bdts\b',
        r'\brepack\b', r'\bproper\b', r'\bs\d+\s*e\d+\b', r'\bseason\s*\d+\b', r'\bepisode\s*\d+\b'
    ]
    for tag in tags:
        t = re.sub(tag, ' ', t, flags=re.I)

    # Replace punctuation with space
    t = re.sub(r'[_.:\-–|/]', ' ', t)
    # Collapse whitespace
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def parse_vsembed_input(raw_input, default_type="movie", default_season=None, default_episode=None):
    """
    Parses any vsembed.ru URL, embed path, or direct ID into:
    (media_id, media_type, season, episode)
    Supports:
      - https://vsembed.ru/embed/movie/tt1300854
      - https://vsembed.ru/embed/movie/68721
      - https://vsembed.ru/embed/tv/1399/1/1
      - https://vsembed.ru/embed/tv/tt0944947/1/1
      - https://vsembed.ru/embed/movie?imdb=tt1300854
      - https://vsembed.ru/embed/tv?tmdb=1399&season=1&episode=1
      - Direct IDs: 'tt1300854' or '68721'
    """
    s = str(raw_input).strip()
    media_id = s
    media_type = default_type or "movie"
    season = default_season
    episode = default_episode

    # Check Query String format: ?imdb=... or ?tmdb=...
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

    # Check Embed Path format: /(?:embed/)?(movie|tv)/([a-zA-Z0-9]+)(?:[/-](\d+))?(?:[/-](\d+))?
    m_path = re.search(r'/(?:embed/)?(movie|tv)/([a-zA-Z0-9]+)(?:[/-](\d+))?(?:[/-](\d+))?', s)
    if m_path:
        media_type = m_path.group(1)
        media_id = m_path.group(2)
        if m_path.group(3):
            season = int(m_path.group(3))
        if m_path.group(4):
            episode = int(m_path.group(4))
        return media_id, media_type, season, episode

    return media_id, media_type, season, episode


def get_vsembed_content_info(media_id, media_type="movie", season=None, episode=None):
    """
    Directly query vsembed.ru Content Info API:
    https://vsembed.ru/info/movie/{id}.json or /info/tv/{id}.json
    Returns title, tmdb_id, imdb_id, poster, quality, seasons, etc.
    """
    if media_type == "tv" and season and episode:
        url = f"https://vsembed.ru/info/tv/{media_id}/{season}/{episode}.json"
    elif media_type == "tv":
        url = f"https://vsembed.ru/info/tv/{media_id}.json"
    else:
        url = f"https://vsembed.ru/info/movie/{media_id}.json"

    try:
        data = _http_get_json(url, timeout=8)
        if data and data.get("status_code") == 200:
            return data
    except Exception:
        pass
    return None


def search_tmdb_multi(query):
    """
    Search movies and TV shows across TMDb by title, numeric TMDb ID, or IMDb ID (tt...).
    Also natively accepts and parses full vsembed.ru embed URLs.
    """
    raw_q = str(query).strip()
    if not raw_q:
        return []

    # If raw_q is a vsembed URL or path, parse it first
    parsed_id, parsed_type, parsed_s, parsed_ep = parse_vsembed_input(raw_q)
    if parsed_id != raw_q:
        raw_q = parsed_id

    items = []

    # Case 1: Direct numeric TMDb ID (e.g. "6435")
    if raw_q.isdigit():
        # Check movie by TMDb ID
        try:
            m_url = f"https://api.themoviedb.org/3/movie/{raw_q}?api_key={TMDB_API_KEY}"
            m_data = _http_get_json(m_url)
            if m_data and m_data.get("id"):
                poster = m_data.get("poster_path")
                backdrop = m_data.get("backdrop_path")
                items.append({
                    "id": str(m_data["id"]),
                    "media_type": "movie",
                    "title": m_data.get("title") or "Unknown Movie",
                    "year": (m_data.get("release_date") or "")[:4],
                    "rating": f"{m_data.get('vote_average', 0.0):.1f}",
                    "overview": m_data.get("overview", ""),
                    "poster_url": f"{TMDB_IMAGE_BASE}w342{poster}" if poster else "",
                    "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{backdrop}" if backdrop else ""
                })
        except Exception:
            pass

        # Check TV by TMDb ID
        try:
            t_url = f"https://api.themoviedb.org/3/tv/{raw_q}?api_key={TMDB_API_KEY}"
            t_data = _http_get_json(t_url)
            if t_data and t_data.get("id"):
                poster = t_data.get("poster_path")
                backdrop = t_data.get("backdrop_path")
                items.append({
                    "id": str(t_data["id"]),
                    "media_type": "tv",
                    "title": t_data.get("name") or "Unknown Series",
                    "year": (t_data.get("first_air_date") or "")[:4],
                    "rating": f"{t_data.get('vote_average', 0.0):.1f}",
                    "overview": t_data.get("overview", ""),
                    "poster_url": f"{TMDB_IMAGE_BASE}w342{poster}" if poster else "",
                    "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{backdrop}" if backdrop else ""
                })
        except Exception:
            pass

        if items:
            return items

    # Case 2: Direct IMDb ID (e.g. "tt0120791")
    if raw_q.startswith("tt") and raw_q[2:].isdigit():
        try:
            f_url = f"https://api.themoviedb.org/3/find/{raw_q}?api_key={TMDB_API_KEY}&external_source=imdb_id"
            f_data = _http_get_json(f_url)
            for m in f_data.get("movie_results", []):
                poster = m.get("poster_path")
                backdrop = m.get("backdrop_path")
                items.append({
                    "id": str(m["id"]),
                    "imdb_id": raw_q,
                    "media_type": "movie",
                    "title": m.get("title") or "Unknown Movie",
                    "year": (m.get("release_date") or "")[:4],
                    "rating": f"{m.get('vote_average', 0.0):.1f}",
                    "overview": m.get("overview", ""),
                    "poster_url": f"{TMDB_IMAGE_BASE}w342{poster}" if poster else "",
                    "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{backdrop}" if backdrop else ""
                })
            for t in f_data.get("tv_results", []):
                poster = t.get("poster_path")
                backdrop = t.get("backdrop_path")
                items.append({
                    "id": str(t["id"]),
                    "imdb_id": raw_q,
                    "media_type": "tv",
                    "title": t.get("name") or "Unknown Series",
                    "year": (t.get("first_air_date") or "")[:4],
                    "rating": f"{t.get('vote_average', 0.0):.1f}",
                    "overview": t.get("overview", ""),
                    "poster_url": f"{TMDB_IMAGE_BASE}w342{poster}" if poster else "",
                    "backdrop_url": f"{TMDB_IMAGE_BASE}w1280{backdrop}" if backdrop else ""
                })
            if items:
                return items
        except Exception:
            pass

    # Case 3: Title text search via TMDb Multi Search
    clean_q = clean_title_for_search(raw_q)
    if not clean_q:
        return []

    url = f"https://api.themoviedb.org/3/search/multi?api_key={TMDB_API_KEY}&query={urllib.parse.quote(clean_q)}"
    try:
        data = _http_get_json(url)
        for r in data.get("results", []):
            m_type = r.get("media_type")
            if m_type not in ("movie", "tv"):
                continue

            item_id = r.get("id")
            title = r.get("title") if m_type == "movie" else r.get("name")
            date = r.get("release_date") if m_type == "movie" else r.get("first_air_date")
            year = date[:4] if date else ""
            overview = r.get("overview", "")
            rating = r.get("vote_average", 0.0)
            poster = r.get("poster_path")
            backdrop = r.get("backdrop_path")

            poster_url = f"{TMDB_IMAGE_BASE}w342{poster}" if poster else ""
            backdrop_url = f"{TMDB_IMAGE_BASE}w1280{backdrop}" if backdrop else ""

            items.append({
                "id": str(item_id),
                "media_type": m_type,
                "title": title or "Unknown",
                "year": year,
                "rating": f"{rating:.1f}" if rating else "N/A",
                "overview": overview,
                "poster_url": poster_url,
                "backdrop_url": backdrop_url
            })
        return items
    except Exception as e:
        print("[LukaConnect] TMDb search error:", e)
        return []


def search_imdb(query):
    """
    Search IMDb via IMDb suggestion API or direct ID lookup.
    Returns list of items with imdb_id, title, year, etc.
    """
    raw_q = str(query).strip()
    if not raw_q:
        return []

    # If it's a numeric ID or starts with tt, leverage TMDb lookup first for rich metadata
    if raw_q.isdigit() or raw_q.startswith("tt"):
        tmdb_res = search_tmdb_multi(raw_q)
        if tmdb_res:
            return tmdb_res

    # Try IMDb suggestion search
    clean_q = clean_title_for_search(raw_q)
    if not clean_q:
        return []

    first_char = clean_q[0].lower()
    enc_q = urllib.parse.quote(clean_q.lower().replace(" ", "_"))
    url = f"https://v3.sg.media-imdb.com/suggestion/{first_char}/{enc_q}.json"
    try:
        data = _http_get_json(url)
        items = []
        for d in data.get("d", []):
            imdb_id = d.get("id")
            if not imdb_id or not imdb_id.startswith("tt"):
                continue
            title = d.get("l")
            year = str(d.get("y", ""))
            q_type = d.get("q", "")
            m_type = "tv" if "series" in q_type or "tv" in q_type else "movie"
            img = d.get("i", {}).get("imageUrl", "")

            items.append({
                "id": imdb_id,
                "imdb_id": imdb_id,
                "media_type": m_type,
                "title": title or "Unknown",
                "year": year,
                "rating": "IMDb",
                "overview": f"Type: {q_type.upper() if q_type else 'Movie'}",
                "poster_url": img,
                "backdrop_url": ""
            })
        return items
    except Exception as e:
        print("[LukaConnect] IMDb search error:", e)
        return []


def get_tv_seasons_and_episodes(tv_id):
    """Fetches seasons and episodes for a TV series from TMDb or vsembed."""
    raw_id = str(tv_id).strip()
    # If it's an IMDb ID, resolve to numeric TMDb ID or query vsembed content info
    if raw_id.startswith("tt"):
        tmdb_items = search_tmdb_multi(raw_id)
        if tmdb_items:
            raw_id = str(tmdb_items[0]["id"])

    url = f"https://api.themoviedb.org/3/tv/{raw_id}?api_key={TMDB_API_KEY}"
    try:
        data = _http_get_json(url)
        seasons_info = []
        for s in data.get("seasons", []):
            s_num = s.get("season_number")
            if s_num == 0:  # Skip specials
                continue
            ep_count = s.get("episode_count", 0)
            name = s.get("name") or f"Season {s_num}"
            seasons_info.append({
                "season_number": s_num,
                "name": name,
                "episode_count": ep_count,
                "poster_path": s.get("poster_path")
            })
        if seasons_info:
            return seasons_info
    except Exception as e:
        print("[LukaConnect] TV series fetch error:", e)

    # Fallback to vsembed info API
    vs_info = get_vsembed_content_info(tv_id, media_type="tv")
    if vs_info and vs_info.get("seasons"):
        seasons_info = []
        for s in vs_info["seasons"]:
            s_num = s.get("season")
            if s_num == 0:
                continue
            seasons_info.append({
                "season_number": s_num,
                "name": f"Season {s_num}",
                "episode_count": s.get("episodes", 0),
                "poster_path": None
            })
        return seasons_info

    return []


def get_season_episodes_list(tv_id, season_num):
    """Fetches episode list for a specific season."""
    raw_id = str(tv_id).strip()
    if raw_id.startswith("tt"):
        tmdb_items = search_tmdb_multi(raw_id)
        if tmdb_items:
            raw_id = str(tmdb_items[0]["id"])

    url = f"https://api.themoviedb.org/3/tv/{raw_id}/season/{season_num}?api_key={TMDB_API_KEY}"
    try:
        data = _http_get_json(url)
        episodes = []
        for ep in data.get("episodes", []):
            ep_num = ep.get("episode_number")
            title = ep.get("name") or f"Episode {ep_num}"
            overview = ep.get("overview", "")
            still = ep.get("still_path")
            still_url = f"{TMDB_IMAGE_BASE}w780{still}" if still else ""
            episodes.append({
                "season_number": season_num,
                "episode_number": ep_num,
                "title": title,
                "overview": overview,
                "still_url": still_url,
                "air_date": ep.get("air_date") or "",
                "runtime": ep.get("runtime") or 0,
            })
        if episodes:
            return episodes
    except Exception as e:
        print("[LukaConnect] Episode list fetch error:", e)

    # Fallback: synthesize episodes from vsembed info
    vs_info = get_vsembed_content_info(tv_id, media_type="tv")
    if vs_info and vs_info.get("seasons"):
        for s in vs_info["seasons"]:
            if s.get("season") == season_num:
                ep_count = s.get("episodes", 0)
                episodes = []
                for i in range(1, ep_count + 1):
                    episodes.append({
                        "season_number": season_num,
                        "episode_number": i,
                        "title": f"Episode {i}",
                        "overview": "",
                        "still_url": ""
                    })
                return episodes

    return []
