import os
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
API_KEY = (os.getenv("TMDB_API_KEY") or "").strip()
DB_PATH = ROOT / "data" / "filmradar.db"
URL = "https://api.themoviedb.org/3/"
REFRESH_DAYS = 30  # fetch a movie again once its details are this old

SCHEMA = """
CREATE TABLE IF NOT EXISTS movie_details (
    movie_id    TEXT PRIMARY KEY REFERENCES movies(id),
    overview    TEXT,
    runtime     INTEGER,         -- minutes
    poster_path TEXT,
    tmdb_rating REAL,            -- out of 10, empty (NULL) if nobody has voted
    tmdb_votes  INTEGER,
    fetched_on  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS movie_genres (
    movie_id TEXT NOT NULL REFERENCES movies(id),
    genre    TEXT NOT NULL,
    PRIMARY KEY (movie_id, genre)
);
CREATE TABLE IF NOT EXISTS reviews (
    id         TEXT PRIMARY KEY,
    movie_id   TEXT NOT NULL REFERENCES movies(id),
    author     TEXT,
    rating     REAL,             -- out of 10, often empty
    content    TEXT NOT NULL,
    url        TEXT,
    created_at TEXT
);
"""


def make_session():
    """TMDB gives you a short API key and a long token. Either one works."""
    session = requests.Session()
    if len(API_KEY) > 40:
        session.headers["Authorization"] = f"Bearer {API_KEY}"
    else:
        session.params = {"api_key": API_KEY}
    return session


def fetch_movie(session, tmdb_id):
    """Return the movie's details and reviews, or None if TMDB lacks it."""
    # tmdb_id already looks like "movie/238", which is what the address needs
    try:
        response = session.get(
            URL + tmdb_id, params={"append_to_response": "reviews"}, timeout=30
        )
    except requests.RequestException as error:
        # The full error can include your key, so only show its type
        raise SystemExit(f"Could not reach TMDB: {type(error).__name__}") from None
    if response.status_code == 404:
        return None
    if not response.ok:
        raise SystemExit(f"TMDB error {response.status_code}: {response.text}")
    return response.json()


def save(db, movie_id, movie):
    votes = movie.get("vote_count") or 0
    db.execute(
        "INSERT OR REPLACE INTO movie_details VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            movie_id,
            movie.get("overview"),
            movie.get("runtime") or None,
            movie.get("poster_path"),
            movie.get("vote_average") if votes else None,
            votes,
            date.today().isoformat(),
        ),
    )
    db.execute("DELETE FROM movie_genres WHERE movie_id = ?", (movie_id,))
    db.executemany(
        "INSERT INTO movie_genres VALUES (?, ?)",
        [(movie_id, genre["name"]) for genre in movie["genres"]],
    )
    db.execute("DELETE FROM reviews WHERE movie_id = ?", (movie_id,))
    db.executemany(
        "INSERT OR REPLACE INTO reviews VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                review["id"],
                movie_id,
                review.get("author"),
                (review.get("author_details") or {}).get("rating"),
                review["content"],
                review.get("url"),
                review.get("created_at"),
            )
            for review in movie["reviews"]["results"]
        ],
    )


def main():
    if not API_KEY:
        raise SystemExit("TMDB_API_KEY was not found in your .env file")
    if not DB_PATH.exists():
        raise SystemExit("Run scripts/update_netflix.py first")

    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    cutoff = (date.today() - timedelta(days=REFRESH_DAYS)).isoformat()
    todo = db.execute(
        """SELECT m.id, m.tmdb_id, m.title
           FROM movies m LEFT JOIN movie_details d ON d.movie_id = m.id
           WHERE m.tmdb_id LIKE 'movie/%'
             AND (d.movie_id IS NULL OR d.fetched_on <= ?)""",
        (cutoff,),
    ).fetchall()
    print(f"{len(todo)} movies to fetch")

    session = make_session()
    for movie_id, tmdb_id, title in todo:
        movie = fetch_movie(session, tmdb_id)
        if movie is None:
            print(f"  not on TMDB, skipped: {title}")
            continue
        with db:  # saves each movie as we go, so a rerun picks up where it stopped
            save(db, movie_id, movie)
        time.sleep(0.1)  # go easy on a free service

    def count(sql):
        return db.execute(sql).fetchone()[0]

    print("Movies with details:", count("SELECT COUNT(*) FROM movie_details"))
    print("Movies with a poster:", count("SELECT COUNT(poster_path) FROM movie_details"))
    print("Movies with a review:", count("SELECT COUNT(DISTINCT movie_id) FROM reviews"))
    print("Reviews saved:", count("SELECT COUNT(*) FROM reviews"))

    print("\nBest rated movies leaving soon (at least 100 votes):")
    for row in db.execute(
        """SELECT c.change_date, m.title, d.tmdb_rating
           FROM changes c
           JOIN movies m ON m.id = c.movie_id
           JOIN movie_details d ON d.movie_id = c.movie_id
           WHERE c.change_type = 'expiring' AND d.tmdb_votes >= 100
             AND c.snapshot_date = (SELECT MAX(snapshot_date) FROM changes)
           ORDER BY d.tmdb_rating DESC LIMIT 5"""
    ):
        print("  {}  {}  {:.1f}/10".format(*row))
    db.close()


if __name__ == "__main__":
    main()