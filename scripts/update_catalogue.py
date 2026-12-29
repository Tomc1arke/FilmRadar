import sqlite3
import time
from datetime import date

import requests

from update_details import API_KEY, DB_PATH, URL, make_session

# One line per catalogue. To add a platform later, add a line with its TMDB
# provider ids. Netflix has two: 8 is Netflix, 1796 is Netflix with ads.
CATALOGUES = [
    {"country": "ie", "service": "netflix", "provider_ids": "8|1796"},
]
MAX_PAGES = 500  # TMDB does not go past page 500 (20 movies a page)
ATTEMPTS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS tmdb_movies (
    tmdb_id        TEXT PRIMARY KEY,  -- like 'movie/238', same as movies.tmdb_id
    title          TEXT NOT NULL,
    original_title TEXT,
    release_year   INTEGER,
    language       TEXT,              -- original language, like 'en'
    overview       TEXT,
    poster_path    TEXT,
    tmdb_rating    REAL,              -- out of 10, empty (NULL) if nobody has voted
    tmdb_votes     INTEGER,
    popularity     REAL,
    updated_on     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tmdb_movie_genres (
    tmdb_id TEXT NOT NULL REFERENCES tmdb_movies(tmdb_id),
    genre   TEXT NOT NULL,
    PRIMARY KEY (tmdb_id, genre)
);
CREATE TABLE IF NOT EXISTS catalogue (
    country    TEXT NOT NULL,
    service    TEXT NOT NULL,
    tmdb_id    TEXT NOT NULL REFERENCES tmdb_movies(tmdb_id),
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL,         -- on the service now if this is the newest date
    PRIMARY KEY (country, service, tmdb_id)
);
"""


def get(session, path, params=None):
    """Ask TMDB for one page, waiting and trying again if it is busy."""
    problem = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = session.get(URL + path, params=params, timeout=30)
        except requests.RequestException as error:
            # The full error can include your key, so only show its type
            problem = type(error).__name__
        else:
            if response.ok:
                return response.json()
            problem = f"error {response.status_code}: {response.text}"
            if response.status_code != 429 and response.status_code < 500:
                break  # trying again will not fix a wrong key, for example
        if attempt < ATTEMPTS:
            time.sleep(attempt * 2)
    raise SystemExit(f"TMDB problem, nothing saved. {problem}")


def fetch_catalogue(session, country, provider_ids):
    """Return every movie in one catalogue, keyed by TMDB id."""
    params = {
        "watch_region": country.upper(),
        "with_watch_providers": provider_ids,
        "with_watch_monetization_types": "flatrate",  # included in the subscription
        "include_video": "true",  # keeps specials and straight-to-video releases
        "sort_by": "title.asc",  # titles stay in order while we turn the pages
        "page": 1,
    }
    movies = {}
    while True:
        data = get(session, "discover/movie", params)
        total, pages = data["total_results"], data["total_pages"]
        if pages > MAX_PAGES:
            raise SystemExit(f"{total} movies is more than TMDB lists in one search")
        for movie in data["results"]:
            movies[movie["id"]] = movie
        if params["page"] % 25 == 0:
            print(f"  page {params['page']} of {pages}", flush=True)
        if params["page"] >= pages:
            break
        params["page"] += 1
        time.sleep(0.1)  # go easy on a free service

    # Do not replace a good catalogue with an empty or half-finished one
    if not movies or len(movies) < total * 0.97:
        raise SystemExit(f"Only got {len(movies)} of {total} movies, nothing saved")
    return movies


def save(db, today, country, service, movies, genre_names):
    for number, movie in movies.items():
        tmdb_id = f"movie/{number}"
        votes = movie.get("vote_count") or 0
        year = (movie.get("release_date") or "")[:4]
        db.execute(
            "INSERT OR REPLACE INTO tmdb_movies VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                tmdb_id,
                movie["title"],
                movie.get("original_title"),
                int(year) if year else None,
                movie.get("original_language"),
                movie.get("overview"),
                movie.get("poster_path"),
                movie.get("vote_average") if votes else None,
                votes,
                movie.get("popularity"),
                today,
            ),
        )
        db.execute("DELETE FROM tmdb_movie_genres WHERE tmdb_id = ?", (tmdb_id,))
        db.executemany(
            "INSERT OR IGNORE INTO tmdb_movie_genres VALUES (?, ?)",
            [
                (tmdb_id, genre_names[genre_id])
                for genre_id in movie.get("genre_ids", [])
                if genre_id in genre_names
            ],
        )
        db.execute(
            """INSERT INTO catalogue VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(country, service, tmdb_id)
               DO UPDATE SET last_seen = excluded.last_seen""",
            (country, service, tmdb_id, today, today),
        )


def print_summary(db, today, country, service):
    where = "c.country = ? AND c.service = ? AND c.last_seen = ?"
    values = (country, service, today)
    total, posters, rated = db.execute(
        f"""SELECT COUNT(*), COUNT(t.poster_path), COUNT(t.tmdb_rating)
            FROM catalogue c JOIN tmdb_movies t ON t.tmdb_id = c.tmdb_id
            WHERE {where}""",
        values,
    ).fetchone()
    print(f"Saved {total} movies on {service} {country.upper()}")
    print(f"  with a poster: {posters}, with a TMDB rating: {rated}")

    # The leaving list comes from a different source, so it is a useful check:
    # a movie that is about to leave should still be in the catalogue today
    leaving, found = db.execute(
        """SELECT COUNT(*), COUNT(c.tmdb_id)
           FROM changes ch
           JOIN movies m ON m.id = ch.movie_id
           LEFT JOIN catalogue c
             ON c.tmdb_id = m.tmdb_id AND c.country = ch.country
             AND c.service = ch.service AND c.last_seen = ?
           WHERE ch.change_type = 'expiring' AND ch.country = ? AND ch.service = ?
             AND (ch.change_date IS NULL OR ch.change_date > ?)
             AND ch.snapshot_date = (SELECT MAX(snapshot_date) FROM changes
                                     WHERE country = ch.country
                                       AND service = ch.service)""",
        (today, country, service, today),
    ).fetchone()
    print(f"  check: {found} of {leaving} leaving soon movies are in this list")

    print("  most popular right now:")
    for title, year in db.execute(
        f"""SELECT t.title, t.release_year
            FROM catalogue c JOIN tmdb_movies t ON t.tmdb_id = c.tmdb_id
            WHERE {where} ORDER BY t.popularity DESC LIMIT 5""",
        values,
    ):
        print(f"    {title} ({year})")


def main():
    if not API_KEY:
        raise SystemExit("TMDB_API_KEY was not found in your .env file")
    if not DB_PATH.exists():
        raise SystemExit("Run scripts/update_netflix.py first")

    today = date.today().isoformat()
    session = make_session()
    genres = get(session, "genre/movie/list")["genres"]
    genre_names = {genre["id"]: genre["name"] for genre in genres}

    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    for item in CATALOGUES:
        country, service = item["country"], item["service"]
        print(f"Fetching {service} {country.upper()}", flush=True)
        movies = fetch_catalogue(session, country, item["provider_ids"])
        with db:  # saves the whole catalogue, or none of it
            save(db, today, country, service, movies, genre_names)
        print_summary(db, today, country, service)
    db.close()


if __name__ == "__main__":
    main()