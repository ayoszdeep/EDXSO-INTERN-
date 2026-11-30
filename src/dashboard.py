# src/dashboard.py
"""Interactive dashboard & live pipeline runner for Micro-Influencer Outreach.
Run from the project root:  streamlit run src/dashboard.py
"""
import copy
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import altair as alt
import pandas as pd
import streamlit as st

from config.settings import load_campaign_config, settings
from src.ai.message_validator import validate_all_messages
from src.ai.personalization import generate_messages
from src.database.db import clear_all_data, fetch_all, get_connection, init_db, record_outreach
from src.database.seed import seed_db_from_exports
from src.discovery.discover import collect_profiles, discover_influencers
from src.enrichment.profile_enricher import enrich_profiles
from src.outreach.dm_manager import export_dm_queue, mark_dm_sent
from src.outreach.email_sender import send_email
from src.outreach.tracker import export_outreach_log, process_outreach, review_messages
from src.processing.filtering import filter_influencers
from src.reports.exporter import export_all

SECRET_KEYS = (
    "XAI_API_KEY",
    "XAI_MODEL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "BREVO_API_KEY",
    "BREVO_SENDER_EMAIL",
    "BREVO_SENDER_NAME",
    "SENDING_MODE",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "TEST_RECIPIENT_OVERRIDE",
)


def sync_streamlit_secrets() -> None:
    """Populate settings from Streamlit Cloud secrets when present."""
    try:
        secrets = st.secrets
    except Exception:
        return
    for key in SECRET_KEYS:
        try:
            val = secrets.get(key)
        except Exception:
            val = None
        if val is not None and not getattr(settings, key, None):
            cleaned = str(val).strip()
            if cleaned and not cleaned.upper().startswith("YOUR_"):
                setattr(settings, key, int(cleaned) if key == "SMTP_PORT" else cleaned)


def build_queries_from_input(raw_query: str) -> List[str]:
    """Expand a single topic like 'football' into multiple YouTube queries to reach 50+ channels."""
    parts = [p.strip() for p in raw_query.split(",") if p.strip()]
    if not parts:
        return []
    if len(parts) > 1:
        return parts
    topic = parts[0]
    return [
        topic,
        f"{topic} highlights",
        f"{topic} training",
        f"{topic} tips",
        f"{topic} analysis",
    ]


def build_live_config(
    base_config: Dict[str, Any],
    topic_query: str,
    target_niche: str,
    extra_keywords: str,
    brand_name: str,
    brand_product: str,
    sender_name: str,
    min_followers: int,
    max_followers: int,
    min_engagement: float,
    max_days: int,
    max_channels: int,
    sending_mode: str,
) -> Dict[str, Any]:
    cfg = copy.deepcopy(base_config)
    queries = build_queries_from_input(topic_query)
    niche_label = (target_niche or queries[0]).strip().title()
    slug = re.sub(r"[^A-Z0-9]+", "_", niche_label.upper()).strip("_") or "CUSTOM"
    cfg["campaign_id"] = f"LIVE_{slug}"
    cfg["campaign_name"] = f"{brand_name} - {niche_label} Micro-Influencer Outreach"
    cfg["brand"] = {
        "name": brand_name.strip() or "DevFlow AI",
        "product": brand_product.strip() or f"a platform built for {niche_label.lower()} creators",
        "product_short": brand_product.strip() or f"a {niche_label.lower()} platform",
        "sender_name": sender_name.strip() or "Creator Partnerships",
        "sender_title": f"Creator Partnerships, {brand_name.strip() or 'Team'}",
        "is_demo_brand": sending_mode != "real",
    }
    cfg["target_niche"] = niche_label
    cfg["target_sub_niches"] = [niche_label]
    cfg["target_keywords"] = [k.strip().lower() for k in extra_keywords.split(",") if k.strip()]
    cfg["search_queries"] = queries
    cfg["search_modes"] = ["relevance", "this_month"]
    cfg["results_per_query"] = 20
    cfg["max_channels"] = max_channels
    cfg["min_followers"] = min_followers
    cfg["max_followers"] = max_followers
    cfg["min_engagement_rate"] = min_engagement
    cfg["max_days_since_last_upload"] = max_days
    cfg["sending_mode"] = sending_mode
    return cfg


def get_active_campaign_id(default_id: str) -> str:
    if "active_config" in st.session_state:
        return st.session_state["active_config"]["campaign_id"]
    row = fetch_all("SELECT campaign_id FROM messages ORDER BY generated_at DESC LIMIT 1")
    return row[0]["campaign_id"] if row else default_id


st.set_page_config(page_title="Influencer Outreach", layout="wide")
sync_streamlit_secrets()
init_db()
default_config = load_campaign_config()

if not fetch_all("SELECT 1 FROM influencers LIMIT 1"):
    seed_db_from_exports(default_config["campaign_id"])

active_config = st.session_state.get("active_config", default_config)
campaign_id = get_active_campaign_id(active_config["campaign_id"])
if active_config["campaign_id"] != campaign_id and campaign_id == default_config["campaign_id"]:
    active_config = default_config

st.title("Micro-Influencer Outreach")
st.caption(
    f"{active_config['campaign_name']} · campaign `{campaign_id}` · brand: {active_config['brand']['name']}"
)

has_data = bool(fetch_all("SELECT 1 FROM influencers LIMIT 1"))

overview, live_tab, explorer, messages_tab, tracker = st.tabs(
    ["Overview", "Live Search & Pipeline", "Influencers", "Messages", "Outreach tracker"]
)

# ------------------------------------------------------------------ live pipeline
with live_tab:
    st.subheader("Run Live Influencer Discovery & Outreach")
    st.write(
        "Enter any topic or niche (for example `football`, `fitness`, `skincare`, or `python`). "
        "The system will search YouTube live, collect channel stats, filter & score creators, "
        "enrich contact details, generate personalized Email + DM pitches, and run outreach."
    )

    llm_label = (
        f"xAI Grok (`{settings.XAI_MODEL}`)" if settings.XAI_API_KEY
        else (f"Gemini (`{settings.GEMINI_MODEL}`)" if settings.GEMINI_API_KEY
              else (f"OpenAI (`{settings.OPENAI_MODEL}`)" if settings.OPENAI_API_KEY else "Rule-based composer"))
    )
    mail_label = (
        "Brevo API configured" if settings.BREVO_API_KEY
        else ("SMTP configured" if settings.SMTP_USER and settings.SMTP_PASSWORD else "Simulation only (no mail credentials)")
    )
    st.info(f"**Active AI engine:** {llm_label}  |  **Email delivery:** {mail_label}")

    with st.form("live_pipeline_form"):
        c1, c2, c3 = st.columns(3)
        topic_query = c1.text_input("Search topic or comma-separated queries", value="football")
        target_niche = c2.text_input("Target category / niche", value="", placeholder="Auto from search topic")
        extra_keywords = c3.text_input("Extra match keywords (optional)", value="", placeholder="e.g. soccer, premier league")

        b1, b2, b3 = st.columns(3)
        brand_name = b1.text_input("Brand name", value="DevFlow Sports" if topic_query == "football" else active_config["brand"]["name"])
        brand_product = b2.text_input("Product description", value="a performance analytics app for creators and fans")
        sender_name = b3.text_input("Sender name", value=active_config["brand"].get("sender_name", "Creator Partnerships"))

        p1, p2, p3, p4 = st.columns(4)
        min_followers = p1.number_input("Min subscribers", min_value=100, max_value=1000000, value=5000, step=1000)
        max_followers = p2.number_input("Max subscribers", min_value=1000, max_value=5000000, value=100000, step=5000)
        min_engagement = p3.number_input("Min engagement %", min_value=0.0, max_value=50.0, value=1.0, step=0.5)
        max_channels = p4.slider("Max channels to discover", min_value=10, max_value=120, value=50, step=5)

        m1, m2, m3 = st.columns(3)
        use_llm = m1.checkbox(
            "Use AI/LLM personalization when key is set",
            value=bool(settings.XAI_API_KEY or settings.GEMINI_API_KEY or settings.OPENAI_API_KEY),
        )
        send_mode = m2.radio("Email sending mode", ["simulation", "real"], horizontal=True)
        test_override = m3.text_input(
            "Test recipient override (recommended for real mode)",
            value=settings.TEST_RECIPIENT_OVERRIDE or "",
            placeholder="your-email@gmail.com",
        )
        brevo_sender = st.text_input(
            "Verified Brevo sender email (only needed for real Brevo sending)",
            value=settings.BREVO_SENDER_EMAIL or "",
            placeholder="verified-sender@yourdomain.com",
        )

        run_btn = st.form_submit_button("Run Live Pipeline", type="primary")

    if run_btn:
        if not topic_query.strip():
            st.error("Please enter a search topic or query.")
        else:
            live_cfg = build_live_config(
                base_config=default_config,
                topic_query=topic_query,
                target_niche=target_niche,
                extra_keywords=extra_keywords,
                brand_name=brand_name,
                brand_product=brand_product,
                sender_name=sender_name,
                min_followers=int(min_followers),
                max_followers=int(max_followers),
                min_engagement=float(min_engagement),
                max_days=int(default_config.get("max_days_since_last_upload", 90)),
                max_channels=int(max_channels),
                sending_mode=send_mode,
            )
            orig_xai, orig_gem, orig_oai = settings.XAI_API_KEY, settings.GEMINI_API_KEY, settings.OPENAI_API_KEY
            if not use_llm:
                settings.XAI_API_KEY = ""
                settings.GEMINI_API_KEY = ""
                settings.OPENAI_API_KEY = ""
            if test_override.strip():
                settings.TEST_RECIPIENT_OVERRIDE = test_override.strip()
            if brevo_sender.strip():
                settings.BREVO_SENDER_EMAIL = brevo_sender.strip()

            try:
                with st.status(f"Running live pipeline for '{topic_query}'...", expanded=True) as status_box:
                    clear_all_data()
                    st.write(f"1/9 Searching YouTube for: {', '.join(live_cfg['search_queries'])}...")
                    discovered = discover_influencers(config=live_cfg)
                    st.write(f"Discovered {len(discovered)} unique channels. 2/9 Collecting channel metrics & recent videos...")
                    collect_profiles(config=live_cfg)
                    st.write("3/9 Filtering & scoring channels...")
                    filtered = filter_influencers(live_cfg)
                    qualified_n = sum(1 for r in filtered if r["qualification_status"] == "Qualified")
                    st.write(f"Qualified: {qualified_n} of {len(filtered)}. 4/9 Enriching contact emails & socials...")
                    enrich_profiles()
                    st.write("5/9 Generating personalized Email + Instagram DM pitches...")
                    generate_messages(live_cfg)
                    st.write("6/9 Validating word limits & placeholders...")
                    validate_all_messages()
                    st.write("7/9 Applying review rules...")
                    review_messages(live_cfg)
                    st.write(f"8/9 Running outreach ({send_mode} mode)...")
                    process_outreach(live_cfg, mode=send_mode)
                    st.write("9/9 Exporting dataset, messages, and summary...")
                    summary = export_all(live_cfg)
                    status_box.update(
                        label=f"Pipeline complete: {summary['discovered_channels']} discovered, {summary['qualified']} qualified!",
                        state="complete",
                    )
                st.session_state["active_config"] = live_cfg
                st.rerun()
            finally:
                settings.XAI_API_KEY = orig_xai
                settings.GEMINI_API_KEY = orig_gem
                settings.OPENAI_API_KEY = orig_oai

    if st.button("Restore Pre-Collected Demo Dataset (200 Tech Creators)"):
        seed_db_from_exports(default_config["campaign_id"], force=True)
        st.session_state["active_config"] = default_config
        st.rerun()

# ------------------------------------------------------------------ overview
with overview:
    if not has_data:
        st.warning("The database is empty. Use the **Live Search & Pipeline** tab or run `python -m src.main`.")
    else:
        def count(sql, params=()):
            return fetch_all(sql, params)[0]["n"]

        cols = st.columns(5)
        cols[0].metric("Discovered", count("SELECT COUNT(*) AS n FROM influencers"))
        cols[1].metric(
            f"In {active_config['min_followers']:,}-{active_config['max_followers']:,} range",
            count(
                "SELECT COUNT(*) AS n FROM influencers WHERE follower_count BETWEEN ? AND ?",
                (active_config["min_followers"], active_config["max_followers"]),
            ),
        )
        for col, status in zip(cols[2:], ("Qualified", "Needs Review", "Not Qualified")):
            col.metric(
                status,
                count("SELECT COUNT(*) AS n FROM classifications WHERE qualification_status = ?", (status,)),
            )

        cols = st.columns(5)
        cols[0].metric(
            "Qualified with valid email",
            count(
                "SELECT COUNT(*) AS n FROM enrichments e JOIN classifications c USING (influencer_id) "
                "WHERE c.qualification_status = 'Qualified' AND e.email_validation_status = 'valid'"
            ),
        )
        cols[1].metric(
            "Messages generated",
            count("SELECT COUNT(*) AS n FROM messages WHERE campaign_id = ?", (campaign_id,)),
        )
        cols[2].metric(
            "Emails simulated/sent",
            count("SELECT COUNT(*) AS n FROM outreach WHERE channel = 'email' AND status IN ('Simulated', 'Sent')"),
        )
        cols[3].metric(
            "Emails skipped",
            count("SELECT COUNT(*) AS n FROM outreach WHERE channel = 'email' AND status = 'Skipped'"),
        )
        cols[4].metric(
            "DMs ready to send",
            count("SELECT COUNT(*) AS n FROM outreach WHERE channel = 'instagram_dm' AND status = 'Ready for Manual Send'"),
        )

        st.subheader("Why creators were rejected")
        reasons: Dict[str, int] = {}
        for r in fetch_all("SELECT qualification_reason FROM classifications WHERE qualification_status = 'Not Qualified'"):
            for part in (r["qualification_reason"] or "").split("; "):
                key = part.split(":")[0].split(" (")[0].strip()
                if key:
                    reasons[key] = reasons.get(key, 0) + 1
        if reasons:
            chart_df = pd.DataFrame({"reason": list(reasons), "channels": list(reasons.values())})
            st.altair_chart(
                alt.Chart(chart_df).mark_bar().encode(
                    x=alt.X("channels:Q", scale=alt.Scale(domainMin=0), title="channels"),
                    y=alt.Y("reason:N", sort="-x", title=None, axis=alt.Axis(labelLimit=420)),
                    tooltip=["reason", "channels"],
                ),
                width="stretch",
            )
        else:
            st.info("No rejected creators in the current dataset.")

        st.subheader("Export deliverables")
        dl_cols = st.columns(4)
        for col, fname, label in (
            (dl_cols[0], "influencer_dataset.csv", "Download Dataset CSV"),
            (dl_cols[1], "personalized_messages.csv", "Download Messages CSV"),
            (dl_cols[2], "outreach_log.csv", "Download Outreach Log CSV"),
            (dl_cols[3], "instagram_dm_queue.csv", "Download Instagram DM Queue"),
        ):
            fpath = settings.DATA_ROOT / "exports" / fname
            if fpath.exists():
                col.download_button(label, data=fpath.read_bytes(), file_name=fname, mime="text/csv")

# ------------------------------------------------------------------ influencers
with explorer:
    if not has_data:
        st.info("No influencers yet. Run a search in **Live Search & Pipeline**.")
    else:
        rows = fetch_all("""
            SELECT i.name, i.profile_url, i.follower_count AS subscribers, i.engagement_rate AS "engagement_%",
                   c.niche, c.sub_niche, c.content_themes, c.brand_fit_score AS score,
                   c.qualification_status AS status, c.qualification_reason AS reason,
                   e.contact_email AS email, e.email_source_url AS email_source,
                   e.instagram_handle AS instagram, e.website
            FROM influencers i LEFT JOIN classifications c USING (influencer_id)
            LEFT JOIN enrichments e USING (influencer_id)
        """)
        df = pd.DataFrame(rows)
        f1, f2, f3 = st.columns([2, 2, 3])
        status = f1.multiselect("Status", ["Qualified", "Needs Review", "Not Qualified"], default=["Qualified"])
        only_email = f2.checkbox("Only with a valid email")
        query = f3.text_input("Search name or theme")
        view = df[df["status"].isin(status)] if status else df
        if only_email:
            view = view[view["email"].fillna("Not Found") != "Not Found"]
        if query:
            mask = view["name"].str.contains(query, case=False, na=False) | \
                view["content_themes"].str.contains(query, case=False, na=False)
            view = view[mask]
        view = view.sort_values(["score", "subscribers"], ascending=False)
        st.caption(f"{len(view)} of {len(df)} channels")
        st.dataframe(
            view,
            width="stretch",
            hide_index=True,
            column_config={"profile_url": st.column_config.LinkColumn("profile", display_text="open")},
        )

# ------------------------------------------------------------------ messages
with messages_tab:
    msgs = fetch_all("""
        SELECT m.*, i.profile_url, i.follower_count, i.engagement_rate,
               e.contact_email, e.email_validation_status, e.instagram_handle
        FROM messages m JOIN influencers i USING (influencer_id)
        LEFT JOIN enrichments e USING (influencer_id)
        WHERE m.campaign_id = ? ORDER BY m.name
    """, (campaign_id,))
    if not msgs:
        st.info("No messages yet. Run a search in **Live Search & Pipeline** or `python -m src.main`.")
    else:
        by_name = {m["name"]: m for m in msgs}
        m = by_name[st.selectbox("Creator", list(by_name))]
        left, right = st.columns([3, 2])
        with left:
            st.markdown(f"**Subject:** {m['email_subject']}")
            st.info(m["email_body"])
            st.caption(f"{m['email_word_count']} words (limit 60-90)")
            st.markdown("**Instagram DM**")
            st.success(m["instagram_dm"])
            st.caption(f"{m['dm_word_count']} words (limit 15-30)")
        with right:
            st.markdown(f"[{m['name']}]({m['profile_url']})")
            st.write(f"Subscribers: {m['follower_count']:,}")
            st.write(
                f"Engagement: {m['engagement_rate']}%"
                if m["engagement_rate"] is not None
                else "Engagement: Not Found"
            )
            st.write(f"Email: {m['contact_email']}")
            st.write(f"Instagram: {m['instagram_handle']}")
            st.write(f"Collaboration: {m['collaboration_type']}")
            st.write(f"Generated by: {m['generation_method']}")
            st.write(f"Validation: {m['validation_status']}")
            st.caption(f"Signals used: {m['personalization_signals']}")
            st.write(f"**Review status: {m['review_status']}**")
            a, r = st.columns(2)
            for label, new_status, col in (("Approve", "Approved", a), ("Reject", "Rejected", r)):
                if col.button(
                    label,
                    key=f"{label}-{m['message_id']}",
                    disabled=(label == "Approve" and m["validation_status"] != "Valid"),
                ):
                    with get_connection() as conn:
                        conn.execute(
                            "UPDATE messages SET review_status = ?, reviewed_at = ? WHERE message_id = ?",
                            (new_status, datetime.now(timezone.utc).isoformat(), m["message_id"]),
                        )
                    st.rerun()

            can_send = m["review_status"] == "Approved" and (m.get("contact_email") or "Not Found") != "Not Found"
            send_label = "Send Real Email (Brevo/SMTP)" if settings.BREVO_API_KEY or (settings.SMTP_USER and settings.SMTP_PASSWORD) else "Simulate Email Send"
            if st.button(send_label, key=f"send-{m['message_id']}", disabled=not can_send):
                brand = active_config["brand"]
                signature = f"{brand.get('sender_name', '')}\n{brand.get('sender_title', '')}".strip()
                use_real = bool(settings.BREVO_API_KEY and settings.BREVO_SENDER_EMAIL) or bool(settings.SMTP_USER and settings.SMTP_PASSWORD)
                mode = "real" if use_real else "simulation"
                outcome = send_email(m["contact_email"], m["email_subject"], m["email_body"], mode, signature)
                record_outreach({
                    "influencer_id": m["influencer_id"],
                    "campaign_id": campaign_id,
                    "channel": "email",
                    "recipient_contact": m["contact_email"],
                    **outcome,
                })
                export_outreach_log(campaign_id)
                if outcome["status"] in ("Sent", "Simulated"):
                    st.success(f"{outcome['status']}: {outcome.get('notes') or m['contact_email']}")
                else:
                    st.error(f"{outcome['status']}: {outcome.get('notes')}")
        st.caption("Approved messages are also picked up by `python -m src.main --outreach`.")

# ------------------------------------------------------------------ tracker
with tracker:
    log = pd.DataFrame(fetch_all("""
        SELECT o.influencer_id, i.name AS influencer, o.channel, o.recipient_contact AS contact,
               CASE WHEN m.message_id IS NULL THEN 'No' ELSE 'Yes' END AS message_generated,
               m.review_status, o.status, o.sent_at AS date, o.notes
        FROM outreach o JOIN influencers i USING (influencer_id)
        LEFT JOIN messages m ON m.influencer_id = o.influencer_id AND m.campaign_id = o.campaign_id
        WHERE o.campaign_id = ? ORDER BY i.name, o.channel
    """, (campaign_id,)))
    if log.empty:
        st.info("No outreach recorded yet. Run **Live Search & Pipeline** or `python -m src.main --outreach`.")
    else:
        channel = st.radio("Channel", ["email", "instagram_dm"], horizontal=True)
        filtered_log = log[log["channel"] == channel]
        st.dataframe(filtered_log.drop(columns=["influencer_id"]), width="stretch", hide_index=True)
        if channel == "instagram_dm":
            ready_dms = filtered_log[filtered_log["status"] == "Ready for Manual Send"]
            if not ready_dms.empty:
                dm_map = {f"{r['influencer']} ({r['contact']})": r["influencer_id"] for _, r in ready_dms.iterrows()}
                picked = st.selectbox("Mark Instagram DM as manually sent", list(dm_map))
                if st.button("Mark DM as Sent"):
                    mark_dm_sent([dm_map[picked]], campaign_id)
                    export_dm_queue(campaign_id)
                    export_outreach_log(campaign_id)
                    st.rerun()
        st.caption("Instagram DMs are sent by hand; you can also mark them with `python -m src.main --mark-dm-sent <influencer_id>`.")
