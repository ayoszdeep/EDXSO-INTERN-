# tests/test_seed.py
import json
from pathlib import Path

from config.settings import settings
from src.database.db import fetch_all
from src.database.seed import seed_db_from_exports


def test_seed_populates_empty_db_from_committed_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_PATH", tmp_path / "seeded.db")
    data_root = Path(__file__).resolve().parent.parent / "data"
    summary = json.loads((data_root / "exports" / "run_summary.json").read_text(encoding="utf-8"))

    seeded = seed_db_from_exports(summary["campaign_id"], data_root=data_root)
    assert seeded is True

    assert fetch_all("SELECT COUNT(*) AS n FROM influencers")[0]["n"] == summary["discovered_channels"]
    assert fetch_all("SELECT COUNT(*) AS n FROM classifications WHERE qualification_status = 'Qualified'")[0]["n"] == summary["qualified"]
    assert fetch_all(
        "SELECT COUNT(*) AS n FROM enrichments e JOIN classifications c USING (influencer_id) "
        "WHERE c.qualification_status = 'Qualified' AND e.email_validation_status = 'valid'"
    )[0]["n"] == summary["shortlist_with_valid_email"]
    assert fetch_all("SELECT COUNT(*) AS n FROM messages WHERE campaign_id = ?", (summary["campaign_id"],))[0]["n"] == summary["messages_generated"]
    assert fetch_all("SELECT COUNT(*) AS n FROM outreach WHERE campaign_id = ?", (summary["campaign_id"],))[0]["n"] == sum(
        summary["outreach_by_channel_status"].values()
    )

    # Calling a second time is a safe no-op
    assert seed_db_from_exports(summary["campaign_id"], data_root=data_root) is False
