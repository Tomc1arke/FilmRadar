import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "filmradar.db"
STATIC_DIR = Path(__file__).resolve().parent / "static"
PAGE_SIZE = 48

# Everything on the service now, with the leaving date if there is one
ALL_SQL = """
SELECT t.tmdb_id AS id, t.title, t.original_title, t.release_year,
       e.runtime, t.overview, t.poster_path, t.tmdb_rating, t.tmdb_votes,
       r.imdb_rating, r.imdb_votes, t.popularity, l.change_type, l.change_date,
       (SELECT GROUP_CONCAT(genre, ', ') FROM tmdb_movie_genres g
        WHERE g.tmdb_id = t.tmdb_id) AS genres
FROM catalogue c
JOIN tmdb_movies t ON t.tmdb_id = c.tmdb_id
LEFT JOIN tmdb_extras e ON e.tmdb_id = c.tmdb_id
LEFT JOIN imdb_ratings r ON r.imdb_id = e.imdb_id
LEFT JOIN (
    SELECT m.tmdb_id, ch.change_type, MIN(ch.change_date) AS change_date
    FROM changes ch JOIN movies m ON m.id = ch.movie_id
    WHERE ch.country = :country AND ch.service = :service
      AND ch.snapshot_date = :snapshot AND ch.change_type = 'expiring'
      AND (ch.change_date IS NULL OR ch.change_date >= :today)
    GROUP BY m.tmdb_id
) l ON l.tmdb_id = t.tmdb_id
WHERE c.country = :country AND c.service = :service AND c.last_seen = :updated
"""

# Movies leaving or coming, from the newest snapshot. Dates that have already
# passed are left out, in case the daily update has not run for a while.
CHANGES_SQL = """
SELECT m.id, m.title, NULL AS original_title, m.release_year,
       d.runtime, d.overview, d.poster_path, d.tmdb_rating, d.tmdb_votes,
       r.imdb_rating, r.imdb_votes, NULL AS popularity, ch.change_type, ch.change_date,
       (SELECT GROUP_CONCAT(genre, ', ') FROM movie_genres g
        WHERE g.movie_id = m.id) AS genres
FROM changes ch
JOIN movies m ON m.id = ch.movie_id
LEFT JOIN movie_details d ON d.movie_id = m.id
LEFT JOIN imdb_ratings r ON r.imdb_id = m.imdb_id
WHERE ch.country = :country AND ch.service = :service
  AND ch.snapshot_date = :snapshot AND ch.change_type = :change_type
  AND (ch.change_date IS NULL OR ch.change_date >= :today)
"""

CHANGE_TYPES = {"leaving": "expiring", "coming": "upcoming"}

# The only sort orders the page can ask for
SORTS = {
    "popular": "popularity DESC",
    "date": "change_date IS NULL, change_date",
    # A rating from only a few people is not reliable, so those go last
    "imdb": "COALESCE(imdb_votes, 0) >= 1000 DESC, imdb_rating DESC, imdb_votes DESC",
    "tmdb": "COALESCE(tmdb_votes, 0) >= 100 DESC, tmdb_rating DESC, tmdb_votes DESC",
    "newest": "release_year DESC, popularity DESC",
    "shortest": "runtime IS NULL, runtime",
    "title": "title COLLATE NOCASE",
}

app = FastAPI(title="FilmRadar")


def simplify(text, gap):
    """Lower case, no accents, and punctuation replaced by gap."""
    letters = unicodedata.normalize("NFKD", text.lower())
    kept = "".join(
        letter if letter.isalnum() or letter.isspace() else gap
        for letter in letters
        if not unicodedata.combining(letter)
    )
    return " ".join(kept.split())


def match(title, search):
    """2 if the title is exactly the search, 1 if it contains it, otherwise 0."""
    if not title:
        return 0
    best = 0
    # Trying both ways lets "spider man" and "spiderman" find "Spider-Man"
    for gap in (" ", ""):
        have, want = simplify(title, gap), simplify(search, gap)
        if have == want:
            return 2
        if want in have:
            best = 1
    return best


@contextmanager
def open_db():
    if not DB_PATH.exists():
        raise HTTPException(503, "No database yet. Run scripts/daily_update.py")
    # mode=ro opens the database read-only, so the website can never change it
    db = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.create_function("match", 2, match, deterministic=True)
    try:
        yield db
    except sqlite3.OperationalError as error:
        raise HTTPException(503, f"{error}. Run scripts/daily_update.py") from None
    finally:
        db.close()


def newest(db, table, column, country, service):
    return db.execute(
        f"SELECT MAX({column}) FROM {table} WHERE country = ? AND service = ?",
        (country, service),
    ).fetchone()[0]


@app.get("/api/movies")
def get_movies(
    show: str = Query("all", pattern="^(all|leaving|coming)$"),
    search: str = Query("", max_length=100),
    genre: str = "",
    sort: str = "popular",
    page: int = Query(1, ge=1, le=10000),
    country: str = "ie",
    service: str = "netflix",
):
    """One page of movies: all of them, or only those leaving or coming."""
    if sort not in SORTS:
        raise HTTPException(422, f"sort must be one of: {', '.join(SORTS)}")

    with open_db() as db:
        snapshot = newest(db, "changes", "snapshot_date", country, service)
        updated = (
            newest(db, "catalogue", "last_seen", country, service)
            if show == "all"
            else snapshot
        )
        if updated is None:
            raise HTTPException(404, f"No data for {service} in {country}")

        values = {
            "country": country,
            "service": service,
            "snapshot": snapshot,
            "updated": updated,
            "today": date.today().isoformat(),
            "change_type": CHANGE_TYPES.get(show),
            "search": search.strip(),
            "genre": genre,
            "limit": PAGE_SIZE,
            "offset": (page - 1) * PAGE_SIZE,
        }
        filters, order = ["1"], SORTS[sort]
        if values["search"]:
            score = "MAX(match(title, :search), match(original_title, :search))"
            filters.append(f"{score} > 0")
            order = f"{score} DESC, {order}"  # an exact title comes first
        if genre:
            filters.append("INSTR(', ' || genres || ', ', ', ' || :genre || ', ') > 0")

        found = f"""FROM ({ALL_SQL if show == "all" else CHANGES_SQL})
                    WHERE {" AND ".join(filters)}"""
        total = db.execute(f"SELECT COUNT(*) {found}", values).fetchone()[0]
        rows = db.execute(
            f"SELECT * {found} ORDER BY {order}, title, id LIMIT :limit OFFSET :offset",
            values,
        ).fetchall()

    return {
        "updated": updated,
        "total": total,
        "has_more": page * PAGE_SIZE < total,
        "movies": [dict(row) for row in rows],
    }


@app.get("/api/genres")
def get_genres(country: str = "ie", service: str = "netflix"):
    """The genres on one service, for the filter menu."""
    with open_db() as db:
        rows = db.execute(
            """SELECT DISTINCT g.genre
               FROM catalogue c JOIN tmdb_movie_genres g ON g.tmdb_id = c.tmdb_id
               WHERE c.country = ? AND c.service = ? AND c.last_seen = ?
               ORDER BY g.genre""",
            (country, service, newest(db, "catalogue", "last_seen", country, service)),
        ).fetchall()
    return [row["genre"] for row in rows]


# Serves index.html, style.css and app.js. Keep this last, because it catches
# every address that no function above has claimed.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")