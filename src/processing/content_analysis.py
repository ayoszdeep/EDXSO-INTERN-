# src/processing/content_analysis.py
"""Content analysis: niche/sub-niche classification, content themes, content style,
language check and campaign relevance, all derived from the creator's real
channel description, channel tags and recent video titles.
"""
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

# Sub-niche -> (top-level niche, keywords). Keywords are matched on word boundaries.
SUB_NICHES: Dict[str, Tuple[str, List[str]]] = {
    "AI & Machine Learning": ("Technology", [
        "ai", "artificial intelligence", "machine learning", "deep learning", "llm", "llms", "gpt",
        "chatgpt", "claude", "gemini", "openai", "langchain", "langgraph", "rag", "neural network",
        "pytorch", "tensorflow", "ollama", "ai agent", "ai agents", "agentic", "prompt engineering",
        "data science", "computer vision", "nlp", "hugging face", "mcp", "vector database",
    ]),
    "Software Development": ("Technology", [
        "python", "javascript", "typescript", "react", "next.js", "nextjs", "django", "fastapi", "flask",
        "node.js", "nodejs", "coding", "programming", "programmer", "developer", "developers", "api",
        "backend", "frontend", "full stack", "fullstack", "devops", "docker", "kubernetes", "git",
        "github", "vs code", "vscode", "rust", "golang", "java", "c++", "sql", "web development",
        "software engineering", "software engineer", "system design", "leetcode", "linux",
        "automation", "n8n", "copilot", "cursor", "code", "aws", "cloud",
    ]),
    "Consumer Tech": ("Technology", [
        "iphone", "android", "smartphone", "phone", "samsung", "pixel", "laptop", "gadget", "gadgets",
        "unboxing", "camera", "headphones", "earbuds", "smartwatch", "tablet", "ipad", "macbook",
        "tech review", "budget phone", "specs",
    ]),
    "Gaming": ("Gaming", [
        "gaming", "gameplay", "gamer", "minecraft", "fortnite", "gta", "valorant", "walkthrough",
        "let's play", "ps5", "xbox", "nintendo", "steam", "fps", "gaming setup", "setup tour", "rgb",
    ]),
    "Finance & Crypto": ("Finance", [
        "stock", "stocks", "investing", "invest", "crypto", "bitcoin", "trading", "money",
        "personal finance", "fintech", "forex",
    ]),
    "Lifestyle & Vlogs": ("Lifestyle", [
        "vlog", "day in my life", "morning routine", "travel", "fitness", "workout", "skincare",
        "makeup", "fashion", "recipe", "cooking",
    ]),
}

THEMES: Dict[str, List[str]] = {
    "AI agents & LLM apps": ["ai agent", "ai agents", "agentic", "langchain", "langgraph", "rag", "llm", "llms", "mcp"],
    "local and open-source LLMs": ["ollama", "local llm", "llama", "mistral", "deepseek", "qwen", "hugging face"],
    "AI coding tools": ["copilot", "cursor", "claude code", "ai coding", "codex", "windsurf", "vibe coding"],
    "machine learning & data science": ["machine learning", "deep learning", "pytorch", "tensorflow", "data science", "neural network"],
    "Python development": ["python", "fastapi", "django", "flask", "pandas"],
    "web development": ["javascript", "typescript", "react", "next.js", "nextjs", "node.js", "html", "css", "full stack"],
    "automation & no-code": ["automation", "automate", "n8n", "zapier", "make.com", "workflow"],
    "DevOps & cloud": ["devops", "docker", "kubernetes", "aws", "azure", "ci/cd", "cloud", "linux"],
    "developer tooling": ["vs code", "vscode", "extensions", "terminal", "git", "github", "neovim"],
    "career & interviews": ["interview", "career", "job", "resume", "leetcode", "system design", "roadmap"],
    "smartphones & gadgets": ["iphone", "android", "smartphone", "phone", "gadget", "laptop", "unboxing"],
    "gaming": ["gaming", "gameplay", "minecraft", "fortnite", "setup tour", "pc build"],
}

STYLE_PATTERNS: List[Tuple[str, List[str]]] = [
    ("tutorial", ["tutorial", "how to", "step by step", "step-by-step", "course", "learn", "beginners", "crash course", "guide"]),
    ("project build", ["build", "building", "i built", "let's build", "project", "from scratch", "clone"]),
    ("review", ["review", " vs ", "vs.", "compared", "comparison", "best", "worth it", "honest", "tested"]),
    ("news & commentary", ["news", "update", "released", "announced", "just dropped", "is here", "new "]),
]

_WORD_CACHE: Dict[str, re.Pattern] = {}


def _kw_pattern(keyword: str) -> re.Pattern:
    if keyword not in _WORD_CACHE:
        _WORD_CACHE[keyword] = re.compile(r"(?<![\w])" + re.escape(keyword) + r"(?![\w])", re.IGNORECASE)
    return _WORD_CACHE[keyword]


def count_keyword_hits(text: str, keywords: List[str]) -> Counter:
    hits: Counter = Counter()
    for kw in keywords:
        n = len(_kw_pattern(kw).findall(text))
        if n:
            hits[kw] = n
    return hits


_STOPWORDS = {
    "a", "an", "and", "best", "channel", "channels", "for", "how", "in", "of",
    "on", "or", "review", "reviews", "the", "tips", "to", "top", "tutorial",
    "tutorials", "video", "videos", "with",
}


def build_custom_niches(config: Dict[str, Any]) -> Dict[str, Tuple[str, List[str]]]:
    """Build keyword definitions for any campaign sub-niches not already in SUB_NICHES."""
    custom: Dict[str, Tuple[str, List[str]]] = {}
    target_niche = config.get("target_niche") or "General"
    explicit_kw = [k.strip().lower() for k in config.get("target_keywords", []) if k and k.strip()]
    query_terms: List[str] = []
    for q in config.get("search_queries", []):
        q_clean = q.strip().lower()
        if q_clean:
            query_terms.append(q_clean)
            for token in re.findall(r"[a-z0-9][a-z0-9+#.-]*", q_clean):
                if len(token) > 2 and token not in _STOPWORDS:
                    query_terms.append(token)

    for sub in config.get("target_sub_niches", []):
        if sub in SUB_NICHES:
            continue
        sub_tokens = [t for t in re.findall(r"[a-z0-9]+", sub.lower()) if len(t) > 2 and t not in _STOPWORDS]
        niche_tokens = [t for t in re.findall(r"[a-z0-9]+", target_niche.lower()) if len(t) > 2 and t not in _STOPWORDS]
        seen: Dict[str, None] = {}
        for kw in [sub.lower(), target_niche.lower(), *explicit_kw, *sub_tokens, *niche_tokens, *query_terms]:
            if kw and kw not in seen:
                seen[kw] = None
        if seen:
            custom[sub] = (target_niche, list(seen.keys()))
    return custom


def classify_niche(
    titles: List[str],
    description: str = "",
    tags: List[str] = (),
    custom_niches: Optional[Dict[str, Tuple[str, List[str]]]] = None,
) -> Dict[str, Any]:
    """Score each sub-niche; video titles weigh 3x, tags 2x, channel description 1x."""
    title_text = " \n ".join(titles)
    tag_text = " \n ".join(tags or [])
    catalog = {**SUB_NICHES, **(custom_niches or {})}
    scores: Dict[str, int] = {}
    for sub, (_, keywords) in catalog.items():
        scores[sub] = (3 * sum(count_keyword_hits(title_text, keywords).values())
                       + 2 * sum(count_keyword_hits(tag_text, keywords).values())
                       + sum(count_keyword_hits(description, keywords).values()))
    best_sub, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score == 0:
        return {"niche": "Unclassified", "sub_niche": "Unclassified", "niche_scores": scores}
    # Prefer a matching custom campaign sub-niche when tied or directly targeted
    if custom_niches:
        custom_best = max(custom_niches.keys(), key=lambda s: scores.get(s, 0))
        if scores.get(custom_best, 0) > 0 and scores[custom_best] >= best_score:
            best_sub = custom_best
    return {"niche": catalog[best_sub][0], "sub_niche": best_sub, "niche_scores": scores}


def extract_content_themes(
    titles: List[str],
    description: str = "",
    max_themes: int = 3,
    custom_niches: Optional[Dict[str, Tuple[str, List[str]]]] = None,
    fallback_theme: str = "general technology",
) -> List[str]:
    """Top recurring themes, ranked by hits in titles (weighted) and description."""
    text_titles = " \n ".join(titles)
    ranked = []
    for theme, keywords in THEMES.items():
        score = 3 * sum(count_keyword_hits(text_titles, keywords).values()) \
            + sum(count_keyword_hits(description, keywords).values())
        if score:
            ranked.append((score, theme))
    for sub, (_, keywords) in (custom_niches or {}).items():
        hits = count_keyword_hits(text_titles, keywords) + count_keyword_hits(description, keywords)
        for kw, n in hits.most_common(max_themes):
            ranked.append((n * 3, kw))
        if hits and not ranked:
            ranked.append((1, sub.lower()))
    ranked.sort(key=lambda x: -x[0])
    deduped: List[str] = []
    for _, theme in ranked:
        if theme not in deduped:
            deduped.append(theme)
        if len(deduped) >= max_themes:
            break
    return deduped or [fallback_theme]


def detect_content_style(titles: List[str]) -> str:
    """Dominant content format of recent uploads (tutorial, review, ...)."""
    counts: Counter = Counter()
    for title in titles:
        lowered = f" {title.lower()} "
        for style, markers in STYLE_PATTERNS:
            if any(m in lowered for m in markers):
                counts[style] += 1
                break
    return counts.most_common(1)[0][0] if counts else "general"


def detect_language(titles: List[str]) -> str:
    """'English/Latin' if titles are mostly Latin script, else 'Non-Latin script'."""
    letters = [ch for ch in " ".join(titles) if ch.isalpha()]
    if not letters:
        return "Unknown"
    latin = sum(1 for ch in letters if ch.isascii())
    return "English/Latin" if latin / len(letters) >= 0.6 else "Non-Latin script"


def evaluate_content_relevance(
    titles: List[str],
    target_sub_niches: List[str],
    custom_niches: Optional[Dict[str, Tuple[str, List[str]]]] = None,
) -> Tuple[str, List[str]]:
    """How many recent videos match a target sub-niche keyword.
    High = at least 2/3 of videos, Moderate = at least one, Low = none, Unknown = no titles.
    """
    if not titles:
        return "Unknown", []
    catalog = {**SUB_NICHES, **(custom_niches or {})}
    keywords = [kw for sub in target_sub_niches for kw in catalog.get(sub, ("", []))[1]]
    matched_videos = 0
    matched: Counter = Counter()
    for title in titles:
        hits = count_keyword_hits(title, keywords)
        if hits:
            matched_videos += 1
            matched.update(hits)
    if matched_videos == 0:
        level = "Low"
    elif matched_videos / len(titles) >= 2 / 3:
        level = "High"
    else:
        level = "Moderate"
    return level, [kw for kw, _ in matched.most_common(6)]
