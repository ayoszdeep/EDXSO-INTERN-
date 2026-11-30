# src/database/seed.py
"""Seed an empty SQLite database from committed CSV outputs.

Allows the Streamlit dashboard to work immediately on fresh cloud deployments
(e.g. Streamlit Community Cloud) where database/outreach.db is not tracked in Git.
"""
import csv
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import settings
from src.database.db import clear_all_data, fetch_all, get_connection, init_db

LOGGER = logging.getLogger(__name__)


def _read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _to_int(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None
    s = value.strip()
    if not s or s.lower() == "not found":
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _to_float(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    s = value.strip().rstrip("%")
    if not s or s.lower() == "not found":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def seed_db_from_exports(campaign_id: str, data_root: Optional[Path] = None, force: bool = False) -> bool:
    """Populate SQLite tables from committed CSVs if the influencers table is empty (or force=True).

    Returns True if rows were seeded, False if the DB already had data or no CSVs exist.
    """
    init_db()
    if force:
        clear_all_data()
    elif fetch_all("SELECT 1 FROM influencers LIMIT 1"):
        return False

    root = data_root or settings.DATA_ROOT
    discovered = _read_csv(root / "raw" / "discovered_influencers.csv")
    classified = _read_csv(root / "processed" / "classified_influencers.csv")
    enriched = _read_csv(root / "processed" / "enriched_influencers.csv")
    dataset = _read_csv(root / "exports" / "influencer_dataset.csv")
    messages = _read_csv(root / "exports" / "personalized_messages.csv")
    outreach_rows = _read_csv(root / "exports" / "outreach_log.csv")

    if not discovered and not dataset:
        return False

    dataset_by_id = {r["influencer_id"]: r for r in dataset if r.get("influencer_id")}

    with get_connection() as conn:
        for r in discovered:
            ds = dataset_by_id.get(r["influencer_id"], {})
            conn.execute(
                """
                INSERT OR IGNORE INTO influencers (
                    influencer_id, name, handle, platform, profile_url,
                    follower_count, discovery_keyword, discovery_video_url,
                    source, discovered_at, engagement_rate, avg_views,
                    videos_measured, last_upload_date, collection_status, collected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["influencer_id"],
                    r["name"],
                    r.get("handle") or "",
                    r.get("platform") or "YouTube",
                    r["profile_url"],
                    _to_int(r.get("follower_count")),
                    r.get("discovery_keyword") or "",
                    r.get("discovery_video_url") or "",
                    r.get("source") or "",
                    r.get("discovered_at") or "",
                    _to_float(r.get("engagement_rate")),
                    _to_int(r.get("avg_views")),
                    _to_int(r.get("videos_measured")),
                    r.get("last_upload_date") or None,
                    r.get("collection_status") or "Collected",
                    ds.get("collected_at") or r.get("discovered_at") or "",
                ),
            )

        for r in classified:
            conn.execute(
                """
                INSERT OR IGNORE INTO classifications (
                    influencer_id, niche, sub_niche, content_themes,
                    content_style, content_match, matched_keywords,
                    days_since_upload, brand_fit_score, score_breakdown,
                    qualification_status, qualification_reason, review_required
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["influencer_id"],
                    r.get("niche") or "",
                    r.get("sub_niche") or "",
                    r.get("content_themes") or "",
                    r.get("content_style") or "",
                    r.get("content_match") or "",
                    r.get("matched_keywords") or "",
                    _to_int(r.get("days_since_upload")),
                    _to_int(r.get("brand_fit_score")),
                    r.get("score_breakdown") or "",
                    r.get("qualification_status") or "",
                    r.get("qualification_reason") or "",
                    r.get("review_required") or "",
                ),
            )

        for r in enriched:
            conn.execute(
                """
                INSERT OR IGNORE INTO enrichments (
                    influencer_id, contact_email, email_source, email_source_url,
                    email_validation_status, instagram_handle, instagram_url,
                    website, audience_age, audience_gender, audience_geography
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["influencer_id"],
                    r.get("contact_email") or "Not Found",
                    r.get("email_source") or "Not Found",
                    r.get("email_source_url") or "Not Found",
                    r.get("email_validation_status") or "not_found",
                    r.get("instagram_handle") or "Not Found",
                    r.get("instagram_url") or "Not Found",
                    r.get("website") or "Not Found",
                    r.get("audience_age") or "Not Found",
                    r.get("audience_gender") or "Not Found",
                    r.get("audience_geography") or "Not Found",
                ),
            )

        for r in messages:
            conn.execute(
                """
                INSERT OR IGNORE INTO messages (
                    influencer_id, campaign_id, name, email_subject, email_body,
                    email_word_count, instagram_dm, dm_word_count,
                    personalization_signals, collaboration_type, generation_method,
                    validation_status, validation_errors, review_status, generated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["influencer_id"],
                    campaign_id,
                    r.get("name") or "",
                    r.get("email_subject") or "",
                    r.get("email_body") or "",
                    _to_int(r.get("email_word_count")) or 0,
                    r.get("instagram_dm") or "",
                    _to_int(r.get("dm_word_count")) or 0,
                    r.get("personalization_signals") or "",
                    r.get("collaboration_type") or "",
                    r.get("generation_method") or "",
                    r.get("validation_status") or "",
                    r.get("validation_errors") or "",
                    r.get("review_status") or "Pending Review",
                    r.get("generated_at") or "",
                ),
            )

        for r in outreach_rows:
            conn.execute(
                """
                INSERT OR IGNORE INTO outreach (
                    influencer_id, campaign_id, channel, recipient_contact,
                    status, sent_at, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["influencer_id"],
                    campaign_id,
                    r["channel"],
                    r.get("contact") or "Not Found",
                    r["status"],
                    r.get("date") or None,
                    r.get("notes") or None,
                ),
            )

    LOGGER.info("Seeded database from CSV exports (%d influencers, %d messages)", len(discovered), len(messages))
    return True
