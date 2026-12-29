import html
import os
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
API_KEY = os.getenv("STREAMING_API_KEY")
DB_PATH = ROOT / "data" / "filmradar.db"
URL = "https://api.movieofthenight.com/v4/changes"
COUNTRY = "ie"
SERVICE = "netflix"
MAX_PAGES = 10  # protects your 1,000 free requests a month

SCHEMA = """
CREATE TABLE IF NOT EXISTS movies (
    id           TEXT PRIMARY KEY,
    tmdb_id      TEXT,
    imdb_id      TEXT,
    title        TEXT NOT NULL,
    release_year INTEGER
);
CREATE TABLE IF NOT EXISTS changes (
    snapshot_date TEXT NOT NULL,  -- the day we asked
    country       TEXT NOT NULL,
    service       TEXT NOT NULL,
    change_type   TEXT NOT NULL,  -- 'upcoming' or 'expiring'
    movie_id      TEXT NOT NULL REFERENCES movies(id),
    change_date   TEXT,           -- empty (NULL) when the date is unknown
    PRIMARY KEY (snapshot_date, country, service, change_type, movie_id)
);
"""


def fetch_changes(change_type):
    """Return (movies, dates), both keyed by the API's movie id."""
    params = {
        "country": COUNTRY,
        "catalogs": SERVICE,
        "change_type": change_type,
        "item_type": "show",
        "show_type": "movie",
        "include_unknown_dates": "true",
    }
    movies, dates = {}, {}
    for _ in range(MAX_PAGES):
        response = requests.get(
            URL, headers={"X-API-Key": API_KEY}, params=params, timeout=30
        )
        if not response.ok:
            raise SystemExit(f"API error {response.status_code}: {response.text}")
        data = response.json()
        movies.update(data["shows"])

        for change in data["changes"]:
            timestamp = change.get("timestamp")
            day = (
                datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()
                if timestamp
                else None
            )
            # If a movie is listed twice, keep a known date over an unknown one
            dates[change["showId"]] = day or dates.get(change["showId"])

        if not data["hasMore"]:
            return movies, dates
        params["cursor"] = data["nextCursor"]
    raise SystemExit(f"More than {MAX_PAGES} pages of {change_type}: nothing saved")


def save(db, today, change_type, movies, dates):
    db.executemany(
        """INSERT INTO movies VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
               tmdb_id = excluded.tmdb_id,
               imdb_id = excluded.imdb_id,
               title = excluded.title,
               release_year = excluded.release_year""",
        [
            (
                movie_id,
                movie.get("tmdbId"),
                movie.get("imdbId"),
                html.unescape(movie["title"]),
                movie.get("releaseYear"),
            )
            for movie_id, movie in movies.items()
        ],
    )
    # Replace today's rows, so running twice in a day is safe
    db.execute(
        """DELETE FROM changes WHERE snapshot_date = ? AND country = ?
           AND service = ? AND change_type = ?""",
        (today, COUNTRY, SERVICE, change_type),
    )
    db.executemany(
        "INSERT INTO changes VALUES (?, ?, ?, ?, ?, ?)",
        [
            (today, COUNTRY, SERVICE, change_type, movie_id, day)
            for movie_id, day in dates.items()
        ],
    )


def main():
    if not API_KEY:
        raise SystemExit("STREAMING_API_KEY was not found in your .env file")
    today = date.today().isoformat()
    # Fetch everything first, so an API error never leaves half a day saved
    results = {kind: fetch_changes(kind) for kind in ("upcoming", "expiring")}

    DB_PATH.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    with db:  # saves all of it, or none of it
        for kind, (movies, dates) in results.items():
            save(db, today, kind, movies, dates)

    print(f"Saved to {DB_PATH.relative_to(ROOT)}")
    for row in db.execute(
        """SELECT snapshot_date, change_type, COUNT(*), COUNT(change_date)
           FROM changes GROUP BY snapshot_date, change_type"""
    ):
        print("  {}  {}: {} movies, {} with a date".format(*row))
    db.close()


if __name__ == "__main__":
    main()