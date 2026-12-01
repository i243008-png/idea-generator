"""Generate a realistic, deterministic 1,560-card snapshot across 4 sources and 12 niches."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

NICHES: list[dict[str, object]] = [
    {
        "tag": "devtools",
        "trend": "rising",
        "products": [
            ("PrPulse", "Async code review queue with reviewer workload balancing", "PR reviews stall for days in distributed teams"),
            ("SchemaDiff", "Zero-downtime Postgres migration dry-runner for CI", "Production migrations lock tables unexpectedly"),
            ("FlakeHunt", "CI test flakiness root-cause bisecting CLI", "Developers waste hours rerunning flaky test suites"),
            ("TraceLite", "Local OpenTelemetry span viewer for microservices", "Cloud observability tools are too costly for student projects"),
            ("DepAudit", "Offline license and CVE scanner for monorepos", "Supply-chain audit tools leak proprietary manifests"),
            ("EnvVault", "Encrypted local .env sync with PR schema checks", "Teams break builds due to missing environment variables"),
        ],
        "complaints": [
            "Reviewers miss context across multi-repo PRs and export is slow.",
            "Existing dashboards require heavy cloud agents and paid seats.",
            "Students cannot run enterprise CI debuggers on an 8GB laptop.",
        ],
    },
    {
        "tag": "education",
        "trend": "rising",
        "products": [
            ("LectureRAG", "Offline PDF & slide citation tutor for university courses", "Students struggle to trace answers back to exact lecture slides"),
            ("LabCheck", "Automated grading rubric checker for CS lab submissions", "TAs spend weekends grading boilerplate setup errors"),
            ("PeerCode", "Structured peer-review matcher for semester group projects", "Free-riding and uneven commits hurt team project grades"),
            ("VivaPrep", "Interactive architecture oral-defense simulator", "Students fail project vivas because they cannot explain trade-offs"),
            ("MathStep", "Step-by-step symbolic homework verifier with hint ladder", "LLM tutors give final answers instead of guiding steps"),
        ],
        "complaints": [
            "Generic chatbots hallucinate citations and skip course syllabus constraints.",
            "Cloud study apps charge monthly subscriptions students avoid.",
            "No tool verifies code architecture against rubric checklists.",
        ],
    },
    {
        "tag": "ai_ops",
        "trend": "rising",
        "products": [
            ("PromptGate", "Regression test harness and diff viewer for system prompts", "Prompt edits silently break JSON schema adherence"),
            ("TokenGuard", "Per-run spend capper and loop breaker for multi-agent apps", "Runaway agent loops burn API credits overnight"),
            ("RagEval", "Hybrid retrieval benchmark runner with recall@5 CI gates", "Teams ship RAG changes without measuring retrieval quality"),
            ("InjectShield", "Untrusted web text sanitizer for browsing agents", "Scraped pages hijack agent tool calls via hidden text"),
            ("LoraBench", "Latency and MAE comparator for 1B-3B fine-tuned adapters", "Hard to prove when a small LoRA beats a hosted model"),
        ],
        "complaints": [
            "Observability platforms lack deterministic replay of recorded tool outputs.",
            "Teams discover prompt regressions only after users complain.",
            "Fine-tuned small models fail JSON validation without retry fallbacks.",
        ],
    },
    {
        "tag": "security",
        "trend": "rising",
        "products": [
            ("NetPolSim", "Kubernetes NetworkPolicy visualizer and egress tester", "Default clusters allow pods to reach the open internet silently"),
            ("SecretScan", "Pre-commit entropy and API key leak blocker", "Students accidentally commit cloud keys before deadlines"),
            ("SbomWatch", "Container CVE diff tracker on pull requests", "Teams deploy base images with critical OS vulnerabilities"),
            ("AuthLint", "JWT and RBAC misconfiguration fuzzer for FastAPI", "BOLA and missing role checks slip past manual review"),
        ],
        "complaints": [
            "Security scanners dump hundreds of noisy false positives.",
            "Students need simple egress tests for Kind and Minikube clusters.",
        ],
    },
    {
        "tag": "data_eng",
        "trend": "flat",
        "products": [
            ("JsonlClean", "Streaming deduplicator and schema validator for LLM datasets", "Dirty training JSONL files crash fine-tuning runs mid-epoch"),
            ("DuckSync", "Incremental Postgres-to-Parquet snapshot exporter", "Analytical queries slow down transactional app databases"),
            ("VectorDiff", "Embedding drift monitor across weekly index rebuilds", "RAG accuracy degrades silently after ingestion updates"),
            ("CsvContract", "Data contract tester for messy CSV pipelines", "Upstream column renames break downstream dashboards"),
        ],
        "complaints": [
            "Spark and Airflow are overkill for small 2-person student pipelines.",
            "Silent duplicate ingestion inflates evaluation metrics.",
        ],
    },
    {
        "tag": "productivity",
        "trend": "saturated",
        "products": [
            ("FocusBoard", "Minimalist Kanban board with Pomodoro timer", "Developers feel overwhelmed by bloated project trackers"),
            ("NoteSync", "Markdown daily journal with backlinks", "Note apps lock user data behind proprietary sync"),
            ("TweetCraft", "AI social post rewriter and scheduler", "Founders spend too long writing launch threads"),
            ("MeetSum", "Zoom call transcript summarizer", "Teams forget action items after standups"),
        ],
        "complaints": [
            "Dozens of identical Kanban and AI note wrappers launch every week.",
            "Free built-in features in Notion, Linear, and GitHub Projects dominate.",
        ],
    },
    {
        "tag": "healthtech",
        "trend": "flat",
        "products": [
            ("PosturePing", "Webcam-free desk stretch reminder using keyboard cadence", "Developers suffer neck strain during long coding sprints"),
            ("LabGlossary", "Plain-English explainer for personal blood test PDFs", "Patients struggle to understand lab reference ranges"),
            ("SleepLog", "Offline circadian rhythm diary for shift workers", "Health trackers sell sensitive biometric logs to ad networks"),
        ],
        "complaints": [
            "Medical diagnosis apps face strict HIPAA/clinical safety liability.",
            "Users distrust cloud apps handling private patient records.",
        ],
    },
    {
        "tag": "fintech",
        "trend": "flat",
        "products": [
            ("SplitFair", "Receipt OCR expense splitter for student roommates", "Shared apartment bills cause friction and late reimbursements"),
            ("SubWatch", "Local bank CSV parser to flag forgotten SaaS subscriptions", "Developers forget cloud trials that renew automatically"),
            ("GrantTrack", "Research lab budget and hardware purchase tracker", "University labs track reimbursements in fragile spreadsheets"),
        ],
        "complaints": [
            "Connecting live bank APIs requires costly PCI and aggregator compliance.",
            "Manual CSV import workflows feel tedious without smart categorization.",
        ],
    },
    {
        "tag": "climate",
        "trend": "rising",
        "products": [
            ("WattPrint", "Docker container energy and carbon estimator during CI runs", "ML teams have zero visibility into training wattage"),
            ("GridShift", "Batch job scheduler targeting low-carbon electricity hours", "Compute-heavy jobs run during peak fossil-fuel grid hours"),
            ("RouteGreen", "Campus carpool and shuttle matcher by timetable", "Solo commuting fills campus parking lots"),
        ],
        "complaints": [
            "Sustainability dashboards report vague estimates without actionable CI hooks.",
            "Students want lightweight CLI energy metrics for local runs.",
        ],
    },
    {
        "tag": "ecommerce",
        "trend": "saturated",
        "products": [
            ("ShopBot", "Shopify store FAQ chatbot widget", "Small merchants answer repetitive shipping questions"),
            ("PricePing", "Browser extension for competitor price alerts", "D2C stores manually check rival product pages"),
            ("ReviewTag", "Sentiment tagger for Amazon product reviews", "Sellers miss recurring defect themes in 1-star reviews"),
        ],
        "complaints": [
            "Crowded marketplace with hundreds of cheap Shopify plugins.",
            "Platform API policy changes frequently break third-party scrapers.",
        ],
    },
    {
        "tag": "legaltech",
        "trend": "flat",
        "products": [
            ("TosDiff", "Plain-language API Terms-of-Service change monitor", "Scraping and API rate-limit rules change without clear alerts"),
            ("LicenseFit", "Open-source compatibility checker for commercial SaaS", "Teams accidentally mix GPL dependencies into proprietary code"),
        ],
        "complaints": [
            "Automated legal advice carries liability; tools must stick to factual diffs.",
        ],
    },
    {
        "tag": "creator",
        "trend": "saturated",
        "products": [
            ("ClipCut", "Auto-captioner and silence trimmer for coding tutorials", "Editing 10-minute demo videos takes 2 hours"),
            ("ThumbTest", "A/B thumbnail contrast previewer", "Technical YouTubers get low click-through rates"),
        ],
        "complaints": [
            "Heavily saturated by CapCut, Descript, and Canva built-in AI tools.",
        ],
    },
]

SOURCES = ["hackernews", "github", "reddit", "producthunt"]
STAGES = ["launched", "seed", "idea", "unknown"]
MONTHS = [
    "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06",
    "2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12",
]


def build_seed_cards(target_count: int = 1560) -> list[dict[str, object]]:
    cards: list[dict[str, object]] = []
    idx = 0
    while len(cards) < target_count:
        niche = NICHES[idx % len(NICHES)]
        tag = str(niche["tag"])
        trend = str(niche["trend"])
        products = niche["products"]  # type: ignore[index]
        complaints = niche["complaints"]  # type: ignore[index]
        prod_name, prod_summary, prod_problem = products[idx % len(products)]  # type: ignore[index]
        complaint = complaints[idx % len(complaints)]  # type: ignore[index]
        source = SOURCES[idx % len(SOURCES)]

        # Bias publication months according to niche trend so M7 time-series sees real slopes
        m_idx = (idx * 7) % 12
        if trend == "rising" and idx % 3 != 0:
            m_idx = 6 + (idx % 6)  # heavier in H2 2026
        elif trend == "saturated" and idx % 2 == 0:
            m_idx = idx % 6  # plateau / older surge
        month = MONTHS[m_idx]
        day = f"{(idx % 27) + 1:02d}"
        pub_date = f"{month}-{day}"

        variant_num = (idx // len(NICHES)) + 1
        name = f"{prod_name} v{variant_num}" if variant_num > 1 else prod_name
        unique_url = f"https://public-archive.example/{source}/{tag}/{idx + 1}"
        cid = f"card_{hashlib.sha256(unique_url.encode()).hexdigest()[:8]}"

        stage = STAGES[idx % len(STAGES)]
        funding = 150000 * ((idx % 10) + 1) if stage == "seed" else None
        text = (
            f"{name} ({tag}, {source}): {prod_summary}. "
            f"Problem: {prod_problem}. User feedback: {complaint} "
            f"Target workflow variant #{variant_num} for {tag} teams."
        )

        cards.append(
            {
                "id": cid,
                "name": name,
                "summary": prod_summary,
                "problem": f"{prod_problem}. {complaint}",
                "customer": f"{tag} builders and students",
                "niche_tags": [tag, source],
                "stage": stage,
                "funding_usd": funding,
                "source": source,
                "url": unique_url,
                "published_at": pub_date,
                "fetched_at": "2026-11-30T00:00:00+00:00",
                "text": text,
            }
        )
        idx += 1
    return cards


def main() -> None:
    out_path = Path(__file__).resolve().parents[2] / "data" / "snapshots" / "seed_cards.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cards = build_seed_cards(1560)
    with out_path.open("w", encoding="utf-8") as f:
        for card in cards:
            f.write(json.dumps(card) + "\n")
    print(f"Wrote {len(cards)} cards to {out_path}")


if __name__ == "__main__":
    main()
