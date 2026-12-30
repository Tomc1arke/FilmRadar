import gzip
import io
import sqlite3
import time
from datetime import date, timedelta

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from update_details import API_KEY, DB_PATH, fetch_movie, make_session

IMDB_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
REFRESH_DAYS = 150  # look a movie up again once its details are this old
RETRY_DAYS = 30  # sooner if TMDB had no IMDb id or running time for it

SCHEMA = """
CREATE TABLE IF NOT EXISTS tmdb_extras (
    tmdb_id    TEXT PRIMARY KEY,
    imdb_id    TEXT,
    runtime    INTEGER,          -- minutes
    fetched_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imdb_ratings (
    imdb_id     TEXT PRIMARY KEY,
    imdb_rating REAL NOT NULL,   -- out of 10
    imdb_votes  INTEGER NOT NULL,
    updated_on  TEXT NOT NULL
);
"""


def days_ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


def update_extras(db):
    """Get the IMDb id and running time of each movie we have not looked up."""
    todo = [
        row[0]
        for row in db.execute(
            """SELECT DISTINCT c.tmdb_id
               FROM catalogue c LEFT JOIN tmdb_extras e ON e.tmdb_id = c.tmdb_id
               WHERE c.last_seen = (SELECT MAX(last_seen) FROM catalogue
                                    WHERE country = c.country AND service = c.service)
                 AND (e.tmdb_id IS NULL OR e.fetched_on <= ?
                      OR ((e.imdb_id IS NULL OR e.runtime IS NULL)
                          AND e.fetched_on <= ?))""",
            (days_ago(REFRESH_DAYS), days_ago(RETRY_DAYS)),
        )
    ]
    print(f"{len(todo)} movies to look up on TMDB", flush=True)

    session = make_session()
    # Wait and try again by itself if TMDB is busy or the Wi-Fi drops for a moment
    retry = Retry(total=5, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))

    for number, tmdb_id in enumerate(todo, start=1):
        movie = fetch_movie(session, tmdb_id) or {}  # empty if TMDB removed it
        with db:  # saves each movie as we go, so a rerun picks up where it stopped
            db.execute(
                "INSERT OR REPLACE INTO tmdb_extras VALUES (?, ?, ?, ?)",
                (
                    tmdb_id,
                    movie.get("imdb_id") or None,
                    movie.get("runtime") or None,
                    date.today().isoformat(),
                ),
            )
        if number % 250 == 0:
            print(f"  {number} of {len(todo)}", flush=True)
        time.sleep(0.05)  # go easy on a free service


def update_imdb(db):
    """Download IMDb's daily ratings file and keep only the movies we have."""
    wanted = {
        row[0]
        for row in db.execute(
            """SELECT imdb_id FROM tmdb_extras WHERE imdb_id IS NOT NULL
               UNION SELECT imdb_id FROM movies WHERE imdb_id IS NOT NULL"""
        )
    }
    print("Downloading IMDb ratings", flush=True)
    try:
        response = requests.get(IMDB_URL, timeout=120)
        response.raise_for_status()
    except requests.RequestException as error:
        raise SystemExit(f"Could not download IMDb ratings: {error}") from None

    today = date.today().isoformat()
    ratings = []
    with gzip.open(io.BytesIO(response.content), "rt", encoding="utf-8") as file:
        if next(file).split() != ["tconst", "averageRating", "numVotes"]:
            raise SystemExit("IMDb changed its ratings file, nothing saved")
        for line in file:
            imdb_id, rating, votes = line.rstrip("\n").split("\t")
            if imdb_id in wanted:
                ratings.append((imdb_id, float(rating), int(votes), today))
    if not ratings:
        raise SystemExit("No IMDb ratings matched, nothing saved")

    with db:  # replaces all of the old ratings, or none of them
        db.execute("DELETE FROM imdb_ratings")
        db.executemany("INSERT INTO imdb_ratings VALUES (?, ?, ?, ?)", ratings)


def print_summary(db):
    total, ids, runtimes, rated = db.execute(
        """SELECT COUNT(*), COUNT(e.imdb_id), COUNT(e.runtime), COUNT(r.imdb_id)
           FROM catalogue c
           LEFT JOIN tmdb_extras e ON e.tmdb_id = c.tmdb_id
           LEFT JOIN imdb_ratings r ON r.imdb_id = e.imdb_id
           WHERE c.last_seen = (SELECT MAX(last_seen) FROM catalogue
                                WHERE country = c.country AND service = c.service)"""
    ).fetchone()
    print(f"Of {total} movies in the catalogue:")
    print(f"  with an IMDb id: {ids}")
    print(f"  with a running time: {runtimes}")
    print(f"  with an IMDb rating: {rated}")

    print("Best rated on IMDb (at least 10,000 votes):")
    for title, year, rating in db.execute(
        """SELECT DISTINCT t.title, t.release_year, r.imdb_rating
           FROM catalogue c
           JOIN tmdb_movies t ON t.tmdb_id = c.tmdb_id
           JOIN tmdb_extras e ON e.tmdb_id = c.tmdb_id
           JOIN imdb_ratings r ON r.imdb_id = e.imdb_id
           WHERE r.imdb_votes >= 10000
             AND c.last_seen = (SELECT MAX(last_seen) FROM catalogue
                                WHERE country = c.country AND service = c.service)
           ORDER BY r.imdb_rating DESC LIMIT 5"""
    ):
        print(f"  {title} ({year}) {rating}/10")


def main():
    if not API_KEY:
        raise SystemExit("TMDB_API_KEY was not found in your .env file")
    if not DB_PATH.exists():
        raise SystemExit("Run scripts/update_netflix.py first")
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    update_extras(db)
    update_imdb(db)
    print_summary(db)
    db.close()


if __name__ == "__main__":
    main()