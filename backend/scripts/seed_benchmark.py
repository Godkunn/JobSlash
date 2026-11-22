"""Deterministic 60-job Indian & Remote benchmark seed and offline embedder."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.database import dispose_engine, get_session_factory  # noqa: E402
from app.db.init_db import init_db  # noqa: E402

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\+\#\.\-]*")
_UPSERT_BATCH_SIZE = 24


def embed_text_deterministic(text_input: str, dim: int = 768) -> list[float]:
    """Generate a deterministic L2-normalized 768-dim feature-hashed embedding.

    Combines unigrams (weight 2.0), word bigrams (weight 1.5), and padded character
    trigrams (weight 0.5) using blake2b so embeddings are identical across processes
    and match MockEmbedder in offline tests and evals.
    """
    if dim <= 0:
        raise ValueError("dim must be positive")

    tokens = _TOKEN_RE.findall((text_input or "").lower())
    if not tokens:
        vec = [0.0] * dim
        vec[0] = 1.0
        return vec

    vec = [0.0] * dim

    def _add_feature(feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        bucket = (h >> 1) % dim
        sign = 1.0 if (h & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    for i, tok in enumerate(tokens):
        _add_feature(f"tok:{tok}", 2.0)
        if i + 1 < len(tokens):
            _add_feature(f"bi:{tok}_{tokens[i + 1]}", 1.5)
        padded = f"^{tok}$"
        for j in range(max(0, len(padded) - 2)):
            _add_feature(f"tri:{padded[j:j + 3]}", 0.5)

    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [x / norm for x in vec]


def format_vector_literal(vec: list[float]) -> str:
    """Format a float vector as a pgvector string literal ``[x1,x2,...]``."""
    return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"


def compute_job_content_hash(job: dict[str, Any]) -> str:
    """Compute SHA-256 content hash over stable job fields (excluding posted_at)."""
    payload = {
        "source": job["source"],
        "external_id": job["external_id"],
        "title": job["title"],
        "company": job["company"],
        "location": job["location"],
        "is_remote": bool(job["is_remote"]),
        "role_type": job["role_type"],
        "experience_level": job["experience_level"],
        "salary_min_inr": job.get("salary_min_inr"),
        "salary_max_inr": job.get("salary_max_inr"),
        "salary_raw": job.get("salary_raw"),
        "skills": sorted(job.get("skills", [])),
        "description": job.get("description", ""),
        "apply_url": job.get("apply_url", ""),
    }
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def build_embedding_text(job: dict[str, Any]) -> str:
    """Construct the canonical text representation used to embed a job."""
    skills_str = ", ".join(job.get("skills", []))
    return (
        f"{job['title']} at {job['company']} ({job['location']}). "
        f"Role: {job['role_type']} {job['experience_level']}. "
        f"Skills: {skills_str}. {job['description']}"
    )


# (external_id, title, company, location, is_remote, role_type, experience_level,
#  salary_min_inr, salary_max_inr, salary_raw, skills, age_days, description)
_BENCHMARK_SPECS: list[
    tuple[
        str,
        str,
        str,
        str,
        bool,
        str,
        str,
        int | None,
        int | None,
        str | None,
        list[str],
        int,
        str,
    ]
] = [
    # --- Bengaluru (14 jobs, is_remote=False) ---
    (
        "bench-001",
        "Senior Backend Engineer (Python & FastAPI)",
        "FinStack India",
        "Bengaluru",
        False,
        "full_time",
        "senior",
        4200000,
        5600000,
        "₹42–₹56 LPA",
        ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker", "AsyncIO"],
        1,
        "Build low-latency payment ledger microservices in Python, FastAPI, and PostgreSQL with asyncpg and Redis caching for high-throughput UPI settlement pipelines in Bengaluru.",
    ),
    (
        "bench-002",
        "Senior Python & FastAPI Platform Engineer",
        "PayGrid Systems",
        "Bengaluru",
        False,
        "full_time",
        "senior",
        4600000,
        6200000,
        "₹46–₹62 LPA",
        ["Python", "FastAPI", "PostgreSQL", "Kafka", "Kubernetes", "gRPC"],
        2,
        "Architect core merchant APIs using Python, FastAPI, PostgreSQL, and Kafka event streams with strict p99 latency SLAs and automated observability in Bengaluru.",
    ),
    (
        "bench-003",
        "Applied AI & LLM Engineer",
        "Sarvam Cloud AI",
        "Bengaluru",
        False,
        "full_time",
        "mid",
        2600000,
        3600000,
        "₹26–₹36 LPA",
        ["Python", "LLM", "RAG", "pgvector", "FastAPI", "PostgreSQL"],
        0,
        "Design production retrieval-augmented generation workflows, hybrid dense-sparse retrieval with pgvector, and LLM evaluation pipelines for Indian enterprise copilots.",
    ),
    (
        "bench-004",
        "Staff Machine Learning Platform Engineer",
        "Kinetix AI",
        "Bengaluru",
        False,
        "full_time",
        "senior",
        5500000,
        7500000,
        "₹55–₹75 LPA",
        ["Python", "PyTorch", "Kubernetes", "MLOps", "Ray", "PostgreSQL"],
        3,
        "Lead distributed model inference infrastructure, GPU scheduling on Kubernetes, and feature store pipelines powering real-time personalization across millions of users.",
    ),
    (
        "bench-005",
        "Frontend Engineer (React & TypeScript)",
        "Razorpay Flow",
        "Bengaluru",
        False,
        "full_time",
        "mid",
        2200000,
        3200000,
        "₹22–₹32 LPA",
        ["React", "TypeScript", "Next.js", "Tailwind CSS", "GraphQL", "Vite"],
        5,
        "Craft accessible, responsive merchant dashboards in React, TypeScript, and Tailwind CSS with real-time streaming analytics and design-system ownership.",
    ),
    (
        "bench-006",
        "Backend Engineer (Go & Kafka)",
        "Zepto Core",
        "Bengaluru",
        False,
        "full_time",
        "junior",
        1200000,
        1600000,
        "₹12–₹16 LPA",
        ["Go", "Kafka", "PostgreSQL", "Redis", "Docker"],
        7,
        "Develop real-time dark-store inventory allocation services in Go and Kafka with PostgreSQL persistence and sub-second dispatch guarantees.",
    ),
    (
        "bench-007",
        "Data Engineer (Spark & Airflow)",
        "Swiggy Analytics",
        "Bengaluru",
        False,
        "full_time",
        "mid",
        2400000,
        3400000,
        "₹24–₹34 LPA",
        ["Python", "Apache Spark", "Airflow", "Snowflake", "SQL", "dbt"],
        10,
        "Own petabyte-scale order telemetry ETL pipelines in Spark, Airflow, dbt, and Snowflake to power demand forecasting and delivery ETA models.",
    ),
    (
        "bench-008",
        "Backend Engineering Intern (Python & APIs)",
        "Groww Labs",
        "Bengaluru",
        False,
        "internship",
        "intern",
        480000,
        600000,
        "₹40k–₹50k/month",
        ["Python", "FastAPI", "PostgreSQL", "Git", "Docker"],
        1,
        "Work alongside senior backend engineers on FastAPI investment portfolio endpoints, PostgreSQL query tuning, and automated pytest integration tests.",
    ),
    (
        "bench-009",
        "AI Research Intern (RAG & pgvector)",
        "Krutrim Studio",
        "Bengaluru",
        False,
        "internship",
        "intern",
        540000,
        720000,
        "₹45k–₹60k/month",
        ["Python", "LLM", "RAG", "pgvector", "NLP"],
        3,
        "Benchmark multilingual embeddings, hybrid BM25 + vector reranking, and prompt-injection guardrails for conversational search assistants.",
    ),
    (
        "bench-010",
        "DevOps & SRE Engineer (Kubernetes & AWS)",
        "Postman India",
        "Bengaluru",
        False,
        "full_time",
        "senior",
        4000000,
        5800000,
        "₹40–₹58 LPA",
        ["Kubernetes", "AWS", "Terraform", "CI/CD", "Prometheus", "Linux"],
        14,
        "Scale multi-region EKS clusters, Terraform infrastructure-as-code, and zero-downtime deployment pipelines supporting global API developer workflows.",
    ),
    (
        "bench-011",
        "Solidity & Web3 Smart Contract Engineer",
        "ChainVault Web3",
        "Bengaluru",
        False,
        "full_time",
        "mid",
        2500000,
        3500000,
        "₹25–₹35 LPA",
        ["Solidity", "Web3", "Blockchain", "Crypto", "TypeScript", "Hardhat"],
        18,
        "Build and audit EVM smart contracts, decentralized custody vaults, and Web3 crypto wallet integrations for institutional blockchain settlement.",
    ),
    (
        "bench-012",
        "Enterprise Java Microservices Consultant",
        "Meridian Consulting",
        "Bengaluru",
        False,
        "full_time",
        "mid",
        1800000,
        2600000,
        "₹18–₹26 LPA",
        ["Java", "Spring Boot", "Microservices", "SQL", "AWS"],
        25,
        "Deliver enterprise client delivery consulting engagements modernizing legacy banking monoliths into Spring Boot microservices on AWS.",
    ),
    (
        "bench-013",
        "Mobile Engineer (Flutter & Dart)",
        "Credence Pay",
        "Bengaluru",
        False,
        "full_time",
        "junior",
        1100000,
        1500000,
        "₹11–₹15 LPA",
        ["Flutter", "Dart", "REST APIs", "Firebase", "Android"],
        30,
        "Build smooth 60fps consumer fintech animations, biometric checkout flows, and offline-first bill payment modules in Flutter.",
    ),
    (
        "bench-014",
        "Contract Platform Architect (Go & Terraform)",
        "ScaleOps India",
        "Bengaluru",
        False,
        "contract",
        "senior",
        4400000,
        6000000,
        "₹44–₹60 LPA (Contract)",
        ["Go", "Terraform", "Kubernetes", "AWS", "PostgreSQL"],
        21,
        "Six-month renewable contract leading multi-tenant platform isolation, Go control-plane services, and Terraform automation for SaaS workloads.",
    ),
    # --- Gurugram (6 jobs, is_remote=False) ---
    (
        "bench-015",
        "Senior Java & Spring Boot Engineer",
        "PolicyBazaar Tech",
        "Gurugram",
        False,
        "full_time",
        "senior",
        3800000,
        5200000,
        "₹38–₹52 LPA",
        ["Java", "Spring Boot", "Kafka", "MySQL", "Redis", "Microservices"],
        2,
        "Design high-concurrency insurance underwriting engines and event-driven Kafka quotation pipelines in Java and Spring Boot.",
    ),
    (
        "bench-016",
        "Junior Python Backend Developer",
        "Delhivery Platform",
        "Gurugram",
        False,
        "full_time",
        "junior",
        900000,
        1300000,
        "₹9–₹13 LPA",
        ["Python", "FastAPI", "Django", "PostgreSQL", "Docker"],
        7,
        "Implement shipment tracking APIs, webhook retry workers, and geospatial hub routing helpers in Python and PostgreSQL.",
    ),
    (
        "bench-017",
        "Full-Stack TypeScript Engineer (Next.js)",
        "Zomato Hyperpure",
        "Gurugram",
        False,
        "full_time",
        "mid",
        2200000,
        3000000,
        "₹22–₹30 LPA",
        ["TypeScript", "Next.js", "React", "Node.js", "PostgreSQL", "Tailwind CSS"],
        14,
        "Build B2B restaurant supply ordering portals and server-rendered catalog search experiences with Next.js, TypeScript, and PostgreSQL.",
    ),
    (
        "bench-018",
        "Data Platform Intern (SQL & Python)",
        "Urban Company Data",
        "Gurugram",
        False,
        "internship",
        "intern",
        360000,
        480000,
        "₹30k–₹40k/month",
        ["Python", "SQL", "Airflow", "dbt", "Pandas"],
        5,
        "Assist analytics engineers in writing automated dbt data-quality tests, SQL warehouse transformations, and Airflow ingestion DAGs.",
    ),
    (
        "bench-019",
        "Junior Cloud & Consulting Analyst",
        "Apex IT Consulting",
        "Gurugram",
        False,
        "full_time",
        "junior",
        850000,
        1250000,
        "₹8.5–₹12.5 LPA",
        ["AWS", "Terraform", "Linux", "Python", "CI/CD"],
        35,
        "Support enterprise client delivery consulting teams with cloud migration runbooks, Terraform templates, and CI/CD pipeline maintenance.",
    ),
    (
        "bench-020",
        "Contract React Native Mobile Developer",
        "Blinkit Apps",
        "Gurugram",
        False,
        "contract",
        "mid",
        2000000,
        2800000,
        "₹20–₹28 LPA (Contract)",
        ["React Native", "TypeScript", "Redux", "iOS", "Android"],
        10,
        "Deliver rapid-checkout cart experiments and real-time rider map tracking features in React Native on a 6-month contract.",
    ),
    # --- Hyderabad (6 jobs, is_remote=False) ---
    (
        "bench-021",
        "Senior Distributed Systems Engineer (Go & Kafka)",
        "Confluent Hub India",
        "Hyderabad",
        False,
        "full_time",
        "senior",
        4800000,
        6800000,
        "₹48–₹68 LPA",
        ["Go", "Kafka", "Kubernetes", "Distributed Systems", "AWS"],
        0,
        "Engineer multi-region streaming brokers, consensus control planes, and high-throughput Kafka connectors in Go.",
    ),
    (
        "bench-022",
        "Machine Learning Engineer (PyTorch & RAG)",
        "ServiceNow Labs",
        "Hyderabad",
        False,
        "full_time",
        "mid",
        2600000,
        3600000,
        "₹26–₹36 LPA",
        ["Python", "PyTorch", "LLM", "RAG", "Elasticsearch", "FastAPI"],
        5,
        "Fine-tune domain-specific enterprise ticket-routing models and deploy hybrid retrieval pipelines with strict faithfulness evaluations.",
    ),
    (
        "bench-023",
        "Junior Frontend Developer (React & Tailwind)",
        "Darwinbox UI",
        "Hyderabad",
        False,
        "full_time",
        "junior",
        850000,
        1200000,
        "₹8.5–₹12 LPA",
        ["React", "JavaScript", "TypeScript", "Tailwind CSS", "HTML", "CSS"],
        18,
        "Implement modular HR workflow builders, interactive org charts, and reusable Tailwind UI components in React.",
    ),
    (
        "bench-024",
        "Data Engineer (dbt & Snowflake)",
        "Micron Analytics India",
        "Hyderabad",
        False,
        "full_time",
        "mid",
        2000000,
        2900000,
        "₹20–₹29 LPA",
        ["dbt", "Snowflake", "SQL", "Python", "Airflow"],
        25,
        "Build semiconductor manufacturing telemetry marts in Snowflake and dbt with lineage tracking and incremental partition merges.",
    ),
    (
        "bench-025",
        "Blockchain & Crypto Backend Engineer",
        "BlockMint Labs",
        "Hyderabad",
        False,
        "full_time",
        "junior",
        1200000,
        1600000,
        "₹12–₹16 LPA",
        ["Blockchain", "Crypto", "Web3", "Node.js", "PostgreSQL", "TypeScript"],
        40,
        "Maintain crypto transaction indexers, on-chain event listeners, and Web3 RPC gateway services for token analytics.",
    ),
    (
        "bench-026",
        "Cloud Infrastructure Intern (AWS & Linux)",
        "HighRadius Cloud",
        "Hyderabad",
        False,
        "internship",
        "intern",
        300000,
        420000,
        "₹25k–₹35k/month",
        ["AWS", "Docker", "Linux", "GitHub Actions", "Python"],
        14,
        "Automate container image scanning, GitHub Actions build workflows, and staging Kubernetes health dashboards.",
    ),
    # --- Pune (5 jobs, is_remote=False) ---
    (
        "bench-027",
        "Backend Python & PostgreSQL Engineer",
        "Druva Systems",
        "Pune",
        False,
        "full_time",
        "mid",
        2200000,
        3100000,
        "₹22–₹31 LPA",
        ["Python", "FastAPI", "PostgreSQL", "AWS", "Docker"],
        3,
        "Build cloud backup metadata catalogs, deduplication control planes, and async PostgreSQL APIs in Python.",
    ),
    (
        "bench-028",
        "Senior Site Reliability Engineer (Terraform & K8s)",
        "PubMatic Pune",
        "Pune",
        False,
        "full_time",
        "senior",
        4000000,
        5400000,
        "₹40–₹54 LPA",
        ["Terraform", "Kubernetes", "AWS", "Go", "Grafana", "CI/CD"],
        10,
        "Manage ultra-low-latency ad-tech Kubernetes fleets, automated failover drills, and Terraform cloud provisioning.",
    ),
    (
        "bench-029",
        "Junior Kotlin Android Developer",
        "Bajaj Finserv Digital",
        "Pune",
        False,
        "full_time",
        "junior",
        900000,
        1350000,
        "₹9–₹13.5 LPA",
        ["Kotlin", "Android", "Jetpack Compose", "REST APIs", "Coroutines"],
        21,
        "Develop Jetpack Compose loan-servicing screens, encrypted local storage, and responsive API integration in Kotlin.",
    ),
    (
        "bench-030",
        "Enterprise Cloud & Java Consultant",
        "Tata Digital Consulting",
        "Pune",
        False,
        "full_time",
        "mid",
        1800000,
        2500000,
        "₹18–₹25 LPA",
        ["Java", "Spring Boot", "Azure", "Microservices", "SQL"],
        45,
        "Partner on enterprise client delivery consulting engagements migrating retail ERP systems to Spring Boot and Azure.",
    ),
    (
        "bench-031",
        "Contract Python Automation Engineer",
        "Persistent QA Labs",
        "Pune",
        False,
        "contract",
        "junior",
        950000,
        1400000,
        "₹9.5–₹14 LPA (Contract)",
        ["Python", "Pytest", "Playwright", "CI/CD", "Docker"],
        30,
        "Build end-to-end API and browser regression suites with pytest and Playwright on a 9-month contract.",
    ),
    # --- Mumbai (5 jobs, is_remote=False) ---
    (
        "bench-032",
        "Senior FinTech Backend Engineer (Python & Postgres)",
        "Jupiter Money",
        "Mumbai",
        False,
        "full_time",
        "senior",
        4400000,
        6000000,
        "₹44–₹60 LPA",
        ["Python", "FastAPI", "PostgreSQL", "Kafka", "Redis", "AWS"],
        1,
        "Scale neobank savings, mutual fund, and UPI ledger services using Python, FastAPI, PostgreSQL, and Kafka in Mumbai.",
    ),
    (
        "bench-033",
        "Full-Stack Next.js & Node.js Engineer",
        "Nykaa Tech",
        "Mumbai",
        False,
        "full_time",
        "mid",
        2100000,
        3000000,
        "₹21–₹30 LPA",
        ["Next.js", "React", "TypeScript", "Node.js", "PostgreSQL"],
        7,
        "Optimize high-traffic e-commerce storefront rendering, personalization widgets, and checkout APIs in Next.js and TypeScript.",
    ),
    (
        "bench-034",
        "Junior Data Analyst & dbt Developer",
        "Dream11 Insights",
        "Mumbai",
        False,
        "full_time",
        "junior",
        1000000,
        1400000,
        "₹10–₹14 LPA",
        ["SQL", "dbt", "Python", "Snowflake", "Spark"],
        14,
        "Model live sports fantasy engagement funnels in Snowflake and dbt with automated anomaly alerts.",
    ),
    (
        "bench-035",
        "DeFi & Crypto Protocol Engineer",
        "DeFiPulse Labs",
        "Mumbai",
        False,
        "full_time",
        "mid",
        2800000,
        3800000,
        "₹28–₹38 LPA",
        ["Solidity", "DeFi", "Web3", "Crypto", "Rust", "TypeScript"],
        21,
        "Implement decentralized crypto liquidity routing contracts, DeFi risk simulations, and Web3 telemetry APIs.",
    ),
    (
        "bench-036",
        "Frontend Engineering Intern (React)",
        "BookMyShow Studio",
        "Mumbai",
        False,
        "internship",
        "intern",
        360000,
        480000,
        "₹30k–₹40k/month",
        ["React", "JavaScript", "Tailwind CSS", "HTML", "CSS"],
        2,
        "Build interactive seat-map UI components and mobile-responsive event discovery pages in React and Tailwind CSS.",
    ),
    # --- Chennai (4 jobs, is_remote=False; all salary_min_inr well below 8M) ---
    (
        "bench-037",
        "Senior SaaS Backend Engineer (Java & Spring Boot)",
        "Freshworks Core",
        "Chennai",
        False,
        "full_time",
        "senior",
        3800000,
        5200000,
        "₹38–₹52 LPA",
        ["Java", "Spring Boot", "PostgreSQL", "Kafka", "Redis"],
        3,
        "Build multi-tenant CRM workflow execution engines in Java, Spring Boot, and PostgreSQL for global SaaS customers.",
    ),
    (
        "bench-038",
        "Mid-Level React & TypeScript Engineer",
        "Zoho Creator",
        "Chennai",
        False,
        "full_time",
        "mid",
        1800000,
        2600000,
        "₹18–₹26 LPA",
        ["React", "TypeScript", "JavaScript", "CSS", "REST APIs"],
        18,
        "Design low-code drag-and-drop canvas editors and schema-driven form renderers in React and TypeScript.",
    ),
    (
        "bench-039",
        "Junior DevOps Engineer (Docker & GitHub Actions)",
        "Chargebee Ops",
        "Chennai",
        False,
        "full_time",
        "junior",
        950000,
        1350000,
        "₹9.5–₹13.5 LPA",
        ["Docker", "Kubernetes", "GitHub Actions", "AWS", "Terraform"],
        25,
        "Maintain CI/CD pipelines, container security scanning, and staging environment automation for billing microservices.",
    ),
    (
        "bench-040",
        "Backend Engineering Intern (Go & SQL)",
        "Kissflow Labs",
        "Chennai",
        False,
        "internship",
        "intern",
        300000,
        450000,
        "₹25k–₹37.5k/month",
        ["Go", "PostgreSQL", "Docker", "REST APIs"],
        7,
        "Contribute to workflow state-machine REST services in Go and write SQL migration verification tests.",
    ),
    # --- Noida (4 jobs, is_remote=False) ---
    (
        "bench-041",
        "Mid-Level Java & Kafka Developer",
        "Paytm Payments",
        "Noida",
        False,
        "full_time",
        "mid",
        2000000,
        2800000,
        "₹20–₹28 LPA",
        ["Java", "Spring Boot", "Kafka", "MySQL", "Redis"],
        5,
        "Build merchant settlement reconciliation consumers and idempotent payment webhook processors in Java and Kafka.",
    ),
    (
        "bench-042",
        "Junior Full-Stack Python & React Engineer",
        "InfoEdge Labs",
        "Noida",
        False,
        "full_time",
        "junior",
        850000,
        1250000,
        "₹8.5–₹12.5 LPA",
        ["Python", "FastAPI", "React", "PostgreSQL", "Tailwind CSS"],
        14,
        "Develop job-search recruiter filtering dashboards in React and FastAPI backed by PostgreSQL full-text search.",
    ),
    (
        "bench-043",
        "Technical Advisory Consultant (Microservices)",
        "Vanguard Advisory Consulting",
        "Noida",
        False,
        "full_time",
        "senior",
        3800000,
        4900000,
        "₹38–₹49 LPA",
        ["Microservices", "Java", "AWS", "Kubernetes", "System Design"],
        35,
        "Lead enterprise client delivery consulting workshops, cloud architecture reviews, and legacy system modernization.",
    ),
    (
        "bench-044",
        "Contract Flutter Mobile Engineer",
        "Pine Labs Mobile",
        "Noida",
        False,
        "contract",
        "mid",
        None,
        None,
        None,
        ["Flutter", "Dart", "Android", "REST APIs", "NFC"],
        40,
        "Deliver Android POS terminal companion flows and merchant settlement receipts in Flutter on a 6-month contract.",
    ),
    # --- Remote (India) (9 jobs, is_remote=True) ---
    (
        "bench-045",
        "Senior AI & RAG Search Engineer (Python & pgvector)",
        "VectorCraft AI",
        "Remote (India)",
        True,
        "full_time",
        "senior",
        4500000,
        6500000,
        "₹45–₹65 LPA",
        ["Python", "FastAPI", "PostgreSQL", "pgvector", "LLM", "RAG"],
        0,
        "Architect hybrid dense + BM25 search engines using PostgreSQL, pgvector HNSW indexes, Reciprocal Rank Fusion, and automated faithfulness evals.",
    ),
    (
        "bench-046",
        "Senior Conversational AI & RAG Engineer",
        "PromptForge India",
        "Remote (India)",
        True,
        "full_time",
        "senior",
        4200000,
        5800000,
        "₹42–₹58 LPA",
        ["Python", "FastAPI", "pgvector", "LLM", "RAG", "OpenAI SDK"],
        1,
        "Build multi-turn tool-calling AI agents with persistent PostgreSQL memory, pgvector semantic retrieval, and prompt-injection defenses.",
    ),
    (
        "bench-047",
        "Mid-Level Backend Python & FastAPI Engineer",
        "Setu API",
        "Remote (India)",
        True,
        "full_time",
        "mid",
        2400000,
        3400000,
        "₹24–₹34 LPA",
        ["Python", "FastAPI", "PostgreSQL", "AsyncIO", "Docker"],
        2,
        "Design Account Aggregator financial data APIs using Python, FastAPI, asyncpg, and PostgreSQL with strong schema validation.",
    ),
    (
        "bench-048",
        "Junior Frontend Engineer (React, Next.js & Tailwind)",
        "Hasura Studio",
        "Remote (India)",
        True,
        "full_time",
        "junior",
        1100000,
        1500000,
        "₹11–₹15 LPA",
        ["React", "Next.js", "TypeScript", "Tailwind CSS", "GraphQL"],
        5,
        "Build developer console query editors, schema visualizers, and responsive dark-mode UI components in React and TypeScript.",
    ),
    (
        "bench-049",
        "Data Engineering Intern (Airflow & Python)",
        "Hevo Data",
        "Remote (India)",
        True,
        "internship",
        "intern",
        420000,
        540000,
        "₹35k–₹45k/month",
        ["Python", "Airflow", "SQL", "Snowflake", "Docker"],
        3,
        "Develop SaaS data-connector extractors in Python and write incremental schema-evolution test suites.",
    ),
    (
        "bench-050",
        "Mobile Engineering Intern (React Native)",
        "Smallcase Apps",
        "Remote (India)",
        True,
        "internship",
        "intern",
        400000,
        520000,
        "₹33k–₹43k/month",
        ["React Native", "TypeScript", "JavaScript", "REST APIs"],
        10,
        "Pair with mobile engineers to build watchlist charts and accessible portfolio cards in React Native.",
    ),
    (
        "bench-051",
        "Contract DevOps & Kubernetes Specialist",
        "InfraPulse Remote",
        "Remote (India)",
        True,
        "contract",
        "mid",
        2400000,
        3300000,
        "₹24–₹33 LPA (Contract)",
        ["Kubernetes", "Terraform", "AWS", "Helm", "CI/CD"],
        18,
        "Implement GitOps ArgoCD delivery pipelines, cluster autoscaling, and cost-optimization guardrails across AWS EKS.",
    ),
    (
        "bench-052",
        "Crypto & Web3 Security Auditor (Solidity)",
        "SolidityCraft",
        "Remote (India)",
        True,
        "full_time",
        "senior",
        4600000,
        6400000,
        "₹46–₹64 LPA",
        ["Solidity", "Web3", "Crypto", "Blockchain", "Foundry", "Security"],
        25,
        "Perform formal security audits of DeFi crypto bridges, Solidity smart contracts, and Web3 governance protocols.",
    ),
    (
        "bench-053",
        "Enterprise Cloud Delivery Consultant",
        "Summit Tech Consulting",
        "Remote (India)",
        True,
        "full_time",
        "junior",
        900000,
        1300000,
        "₹9–₹13 LPA",
        ["AWS", "Docker", "Python", "SQL", "Linux"],
        45,
        "Assist enterprise client delivery consulting teams with cloud environment setup, SQL reporting, and automation scripts.",
    ),
    # --- Remote (Worldwide) (7 jobs, is_remote=True) ---
    (
        "bench-054",
        "Senior Distributed Systems Engineer (Go & Kubernetes)",
        "LinearCloud Global",
        "Remote (Worldwide)",
        True,
        "full_time",
        "senior",
        10500000,
        13500000,
        "$125k–$160k (~₹1.05Cr–₹1.35Cr)",
        ["Go", "Kubernetes", "PostgreSQL", "gRPC", "Distributed Systems"],
        1,
        "Build globally replicated control planes, multi-tenant Postgres sharding, and high-throughput Go services for a distributed developer cloud.",
    ),
    (
        "bench-055",
        "Staff AI Infrastructure Engineer (Python, LLM & Eval)",
        "EvalGrid AI",
        "Remote (Worldwide)",
        True,
        "full_time",
        "senior",
        11500000,
        15000000,
        "$135k–$180k (~₹1.15Cr–₹1.5Cr)",
        ["Python", "LLM", "RAG", "pgvector", "FastAPI", "Kubernetes"],
        0,
        "Lead global LLM evaluation harnesses, semantic retrieval benchmarks, and low-latency inference gateways in Python.",
    ),
    (
        "bench-056",
        "Mid-Level Full-Stack TypeScript Engineer",
        "CalFlow Global",
        "Remote (Worldwide)",
        True,
        "full_time",
        "mid",
        9000000,
        11500000,
        "$108k–$138k (~₹90L–₹1.15Cr)",
        ["TypeScript", "Next.js", "React", "PostgreSQL", "Tailwind CSS"],
        7,
        "Ship open-source scheduling workflows, calendar sync engines, and polished React UI experiences for a distributed global team.",
    ),
    (
        "bench-057",
        "Contract Backend Python & Asyncpg Engineer",
        "NeonBridge Labs",
        "Remote (Worldwide)",
        True,
        "contract",
        "mid",
        9200000,
        12000000,
        "$110k–$144k (~₹92L–₹1.2Cr)",
        ["Python", "FastAPI", "PostgreSQL", "asyncpg", "pgvector"],
        14,
        "Build serverless Postgres PgBouncer-compatible asyncpg data APIs and pgvector hybrid search services on an international contract.",
    ),
    (
        "bench-058",
        "Junior Remote Frontend Developer (React & CSS)",
        "PixelGuild Remote",
        "Remote (Worldwide)",
        True,
        "full_time",
        "junior",
        None,
        None,
        None,
        ["React", "TypeScript", "Tailwind CSS", "Vite", "Accessibility"],
        21,
        "Build accessible design-system primitives, keyboard-navigable drawers, and responsive layouts in React and Tailwind CSS.",
    ),
    (
        "bench-059",
        "Web3 & Blockchain Indexing Engineer (Go & Crypto)",
        "TokenGrid Protocol",
        "Remote (Worldwide)",
        True,
        "contract",
        "junior",
        1300000,
        1600000,
        "₹13–₹16 LPA (Contract)",
        ["Go", "Web3", "Blockchain", "Crypto", "PostgreSQL"],
        30,
        "Build Web3 blockchain log indexers, crypto wallet analytics endpoints, and Postgres time-series tables.",
    ),
    (
        "bench-060",
        "Contract Senior SRE (AWS, Terraform & Observability)",
        "CloudBeacon Global",
        "Remote (Worldwide)",
        True,
        "contract",
        "senior",
        10000000,
        13000000,
        "$120k–$155k (~₹1.0Cr–₹1.3Cr)",
        ["AWS", "Terraform", "Kubernetes", "Prometheus", "CI/CD"],
        35,
        "Harden multi-region AWS infrastructure with Terraform, OpenTelemetry observability, and automated disaster recovery.",
    ),
]


def get_benchmark_jobs(reference_time: datetime | None = None) -> list[dict[str, Any]]:
    """Return 60 deterministic Indian & Remote tech jobs ready for DB seeding or offline evals."""
    anchor = reference_time or datetime.now(timezone.utc).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=timezone.utc)

    jobs: list[dict[str, Any]] = []
    for (
        external_id,
        title,
        company,
        location,
        is_remote,
        role_type,
        experience_level,
        salary_min_inr,
        salary_max_inr,
        salary_raw,
        skills,
        age_days,
        description,
    ) in _BENCHMARK_SPECS:
        job: dict[str, Any] = {
            "source": "benchmark_seed",
            "external_id": external_id,
            "title": title,
            "company": company,
            "location": location,
            "is_remote": is_remote,
            "role_type": role_type,
            "experience_level": experience_level,
            "salary_min_inr": salary_min_inr,
            "salary_max_inr": salary_max_inr,
            "salary_raw": salary_raw,
            "skills": list(skills),
            "description": description,
            "apply_url": f"https://jobs.jobslash.dev/apply/{external_id}",
            "posted_at": anchor - timedelta(days=age_days),
            "is_active": True,
        }
        job["content_hash"] = compute_job_content_hash(job)
        job["embedding"] = embed_text_deterministic(build_embedding_text(job), dim=768)
        jobs.append(job)

    return jobs


_SELECT_EXISTING_SQL = text(
    "SELECT external_id, content_hash FROM jobs WHERE source = 'benchmark_seed'"
)

_REFRESH_UNCHANGED_SQL = text(
    """
    UPDATE jobs
    SET last_seen_at = NOW(), is_active = TRUE, expired_at = NULL
    WHERE source = 'benchmark_seed'
      AND external_id = ANY(CAST(:unchanged_ids AS text[]))
    """
)

_UPSERT_JOB_SQL = text(
    """
    INSERT INTO jobs (
        external_id,
        source,
        title,
        company,
        location,
        is_remote,
        role_type,
        experience_level,
        salary_min_inr,
        salary_max_inr,
        salary_raw,
        skills,
        description,
        apply_url,
        content_hash,
        embedding,
        is_active,
        posted_at,
        last_seen_at,
        expired_at
    ) VALUES (
        :external_id,
        :source,
        :title,
        :company,
        :location,
        :is_remote,
        :role_type,
        :experience_level,
        :salary_min_inr,
        :salary_max_inr,
        :salary_raw,
        :skills,
        :description,
        :apply_url,
        :content_hash,
        CAST(:embedding AS vector),
        :is_active,
        :posted_at,
        NOW(),
        NULL
    )
    ON CONFLICT (source, external_id) DO UPDATE SET
        title = EXCLUDED.title,
        company = EXCLUDED.company,
        location = EXCLUDED.location,
        is_remote = EXCLUDED.is_remote,
        role_type = EXCLUDED.role_type,
        experience_level = EXCLUDED.experience_level,
        salary_min_inr = EXCLUDED.salary_min_inr,
        salary_max_inr = EXCLUDED.salary_max_inr,
        salary_raw = EXCLUDED.salary_raw,
        skills = EXCLUDED.skills,
        description = EXCLUDED.description,
        apply_url = EXCLUDED.apply_url,
        content_hash = EXCLUDED.content_hash,
        embedding = EXCLUDED.embedding,
        is_active = TRUE,
        posted_at = EXCLUDED.posted_at,
        last_seen_at = NOW(),
        expired_at = NULL
    """
)


async def seed_benchmark(
    session: AsyncSession | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    """Idempotently seed benchmark jobs into PostgreSQL using content-hash deduplication."""
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")

    jobs = get_benchmark_jobs()
    if limit is not None:
        jobs = jobs[:limit]

    owns_session = session is None
    if owns_session:
        session_factory = get_session_factory()
        async with session_factory() as owned_session:
            result = await _seed_with_session(owned_session, jobs)
            await owned_session.commit()
            return result

    return await _seed_with_session(session, jobs)


async def _seed_with_session(
    session: AsyncSession,
    jobs: list[dict[str, Any]],
) -> dict[str, int]:
    existing_result = await session.execute(_SELECT_EXISTING_SQL)
    existing_hashes: dict[str, str] = {
        row[0]: row[1] for row in existing_result.fetchall()
    }

    unchanged_ids: list[str] = []
    to_upsert: list[tuple[dict[str, Any], bool]] = []
    for job in jobs:
        ext_id = job["external_id"]
        if ext_id in existing_hashes and existing_hashes[ext_id] == job["content_hash"]:
            unchanged_ids.append(ext_id)
        else:
            is_update = ext_id in existing_hashes
            to_upsert.append((job, is_update))

    if unchanged_ids:
        await session.execute(
            _REFRESH_UNCHANGED_SQL,
            {"unchanged_ids": unchanged_ids},
        )

    inserted_count = 0
    updated_count = 0

    for start in range(0, len(to_upsert), _UPSERT_BATCH_SIZE):
        batch = to_upsert[start : start + _UPSERT_BATCH_SIZE]
        for job, is_update in batch:
            params = {
                "external_id": job["external_id"],
                "source": job["source"],
                "title": job["title"],
                "company": job["company"],
                "location": job["location"],
                "is_remote": job["is_remote"],
                "role_type": job["role_type"],
                "experience_level": job["experience_level"],
                "salary_min_inr": job["salary_min_inr"],
                "salary_max_inr": job["salary_max_inr"],
                "salary_raw": job["salary_raw"],
                "skills": job["skills"],
                "description": job["description"],
                "apply_url": job["apply_url"],
                "content_hash": job["content_hash"],
                "embedding": format_vector_literal(job["embedding"]),
                "is_active": job["is_active"],
                "posted_at": job["posted_at"],
            }
            await session.execute(_UPSERT_JOB_SQL, params)
            if is_update:
                updated_count += 1
            else:
                inserted_count += 1

    return {
        "total": len(jobs),
        "inserted": inserted_count,
        "updated": updated_count,
        "unchanged": len(unchanged_ids),
    }


async def _cli_main(limit: int | None, run_init_db: bool) -> dict[str, int]:
    try:
        if run_init_db:
            await init_db()
        return await seed_benchmark(limit=limit)
    finally:
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed JobSlash 60-job benchmark dataset.")
    parser.add_argument("--limit", type=int, default=None, help="Optional max jobs to seed.")
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Run idempotent schema init_db() before seeding.",
    )
    args = parser.parse_args()
    summary = asyncio.run(_cli_main(limit=args.limit, run_init_db=args.init_db))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
