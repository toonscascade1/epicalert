import os
import logging
import sqlite3
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

import requests
from twilio.rest import Client
from dotenv import load_dotenv


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)


# -----------------------------------------------------------------------------
# Configuration via environment variables
# -----------------------------------------------------------------------------

load_dotenv()  # load values from .env file when running locally

EPIC_COUNTRY = os.getenv("EPIC_COUNTRY", "US")
EPIC_LOCALE = os.getenv("EPIC_LOCALE", "en-US")
EPIC_API_URL = (
    "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
    f"?country={EPIC_COUNTRY}&locale={EPIC_LOCALE}&allowCountries={EPIC_COUNTRY}"
)

# For local use, this is a SQLite file.
# On Vercel, filesystem is ephemeral, so use an external DB URL or hosted SQLite
DB_PATH = os.getenv("EPIC_DB_PATH", "epic_free_games.db")

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM")
TWILIO_WHATSAPP_TO = os.getenv("TWILIO_WHATSAPP_TO")


# -----------------------------------------------------------------------------
# Database helpers (SQLite, simple and local-friendly)
# -----------------------------------------------------------------------------

def get_db_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS games (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            genres TEXT,
            start_date TEXT,
            end_date TEXT,
            url TEXT,
            last_notified_at TEXT
        )
        """
    )
    return conn


# -----------------------------------------------------------------------------
# Epic Store API helpers
# -----------------------------------------------------------------------------

def parse_iso(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def get_product_slug(el: Dict[str, Any]) -> Optional[str]:
    slug = el.get("productSlug")
    if slug:
        return slug.split("/")[0]

    catalog_ns = el.get("catalogNs") or {}
    mappings = catalog_ns.get("mappings") or []
    for m in mappings:
        if m.get("pageSlug"):
            return m["pageSlug"]

    return None


def fetch_free_games() -> List[Dict[str, Any]]:
    logging.info("Fetching Epic free games data")
    resp = requests.get(EPIC_API_URL, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    elements = data.get("data", {}).get("Catalog", {}).get("searchStore", {}).get("elements", [])
    free_games: List[Dict[str, Any]] = []

    now = datetime.now(timezone.utc)

    for el in elements:
        promotions = el.get("promotions") or {}
        promo_offers = promotions.get("promotionalOffers") or []
        upcoming_offers = promotions.get("upcomingPromotionalOffers") or []

        offers = promo_offers or upcoming_offers
        if not offers:
            continue

        for offer_wrapper in offers:
            for offer in offer_wrapper.get("promotionalOffers", []):
                discount = offer.get("discountSetting", {})
                if discount.get("discountType") != "PERCENTAGE":
                    continue
                if discount.get("discountPercentage") != 0:
                    continue

                start_str = offer.get("startDate")
                end_str = offer.get("endDate")
                if not start_str or not end_str:
                    continue

                start_dt = parse_iso(start_str)
                end_dt = parse_iso(end_str)

                # Only keep offers that are currently active
                if not (start_dt <= now <= end_dt):
                    continue

                title = el.get("title") or "Unknown"
                product_slug = get_product_slug(el)
                url = (
                    f"https://store.epicgames.com/{EPIC_LOCALE.split('-')[0]}/p/{product_slug}"
                    if product_slug
                    else "https://store.epicgames.com/"
                )

                genres = [g.get("name") for g in (el.get("tags") or []) if g.get("name")]
                genre_str = ", ".join(genres) if genres else "N/A"

                game_id = el.get("id") or el.get("productSlug") or title

                free_games.append(
                    {
                        "id": game_id,
                        "title": title,
                        "genres": genre_str,
                        "start_date": start_dt.isoformat(),
                        "end_date": end_dt.isoformat(),
                        "url": url,
                    }
                )

    logging.info("Found %d currently free games", len(free_games))
    return free_games


# -----------------------------------------------------------------------------
# Change detection
# -----------------------------------------------------------------------------

def get_existing_game(conn: sqlite3.Connection, game_id: str) -> Optional[Dict[str, Any]]:
    cur = conn.execute(
        "SELECT id, title, genres, start_date, end_date, url, last_notified_at FROM games WHERE id = ?",
        (game_id,),
    )
    row = cur.fetchone()
    if not row:
        return None
    return {
        "id": row[0],
        "title": row[1],
        "genres": row[2],
        "start_date": row[3],
        "end_date": row[4],
        "url": row[5],
        "last_notified_at": row[6],
    }


def upsert_game(conn: sqlite3.Connection, game: Dict[str, Any], notified: bool) -> None:
    now_iso = datetime.now(timezone.utc).isoformat() if notified else None

    existing = get_existing_game(conn, game["id"])
    if existing:
        conn.execute(
            """
            UPDATE games
            SET title = ?, genres = ?, start_date = ?, end_date = ?, url = ?, last_notified_at = COALESCE(last_notified_at, ?)
            WHERE id = ?
            """,
            (
                game["title"],
                game["genres"],
                game["start_date"],
                game["end_date"],
                game["url"],
                now_iso,
                game["id"],
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO games (id, title, genres, start_date, end_date, url, last_notified_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game["id"],
                game["title"],
                game["genres"],
                game["start_date"],
                game["end_date"],
                game["url"],
                now_iso,
            ),
        )
    conn.commit()


def is_new_or_changed(existing: Optional[Dict[str, Any]], game: Dict[str, Any]) -> bool:
    if existing is None:
        return True
    if existing["start_date"] != game["start_date"]:
        return True
    if existing["end_date"] != game["end_date"]:
        return True
    return False


# -----------------------------------------------------------------------------
# WhatsApp via Twilio
# -----------------------------------------------------------------------------

def create_twilio_client() -> Client:
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_FROM and TWILIO_WHATSAPP_TO):
        raise RuntimeError("Twilio configuration missing. Check environment variables.")
    return Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)


def format_message(game: Dict[str, Any]) -> str:
    end_dt = parse_iso(game["end_date"])
    end_str = end_dt.strftime("%Y-%m-%d %H:%M UTC")
    msg = (
        "*Epic Games Free Game Alert*\n\n"
        f"Title: {game['title']}\n"
        f"Genres: {game['genres']}\n"
        f"Free until: {end_str}\n"
        f"Link: {game['url']}\n"
    )
    return msg


def send_whatsapp_alert(client: Client, game: Dict[str, Any]) -> None:
    body = format_message(game)
    logging.info("Sending WhatsApp alert for game '%s'", game["title"])
    client.messages.create(
        from_=TWILIO_WHATSAPP_FROM,
        to=TWILIO_WHATSAPP_TO,
        body=body,
    )


# -----------------------------------------------------------------------------
# Core check function (used by CLI and Vercel handler)
# -----------------------------------------------------------------------------

def run_check() -> dict:
    """
    Run one full check:
    - fetch current free games
    - compare with DB
    - send WhatsApp alerts for new/changed
    - upsert DB

    Returns a small summary dict (useful for API response).
    """
    conn = get_db_conn()
    client = create_twilio_client()

    free_games = fetch_free_games()
    notifications_sent = 0

    for game in free_games:
        existing = get_existing_game(conn, game["id"])
        if is_new_or_changed(existing, game):
            try:
                send_whatsapp_alert(client, game)
                notifications_sent += 1
                upsert_game(conn, game, notified=True)
            except Exception as e:
                logging.error("Failed to send alert for %s: %s", game["title"], e)
        else:
            upsert_game(conn, game, notified=False)

    summary = {
        "free_games_found": len(free_games),
        "notifications_sent": notifications_sent,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
    logging.info("Check complete: %s", summary)
    return summary


if __name__ == "__main__":
    # Simple CLI entry for local runs:
    #   python main.py
    run_check()


