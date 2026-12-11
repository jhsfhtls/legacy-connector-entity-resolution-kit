"""Deterministic hostile legacy ERP/CRM/CSV source generator (seed=42, zero PII)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from lce_kit.shield.path_shield import ClientPathShield

_ADJECTIVES = (
    "Atlântica", "Bandeirante", "Catarinense", "Delta", "Estrela",
    "Fluminense", "Gaúcha", "Horizonte", "Imperatriz", "Jaguariúna",
    "Litorânea", "Mineira", "Norte", "Oceânica", "Paulista",
)
_NOUNS = (
    "Indústria e Comércio", "Serviços Técnicos", "Logística Integrada", "Soluções Digitais",
    "Metalúrgica", "Distribuição", "Engenharia", "Alimentos",
)
_SUFFIXES = ("LTDA", "S/A", "ME", "EPP")
_FORMULA_TRAPS = ("=CMD|'/C calc'!A0", "+2+3", "@SUM(1+1)", "\t=HYPERLINK(\"http://trap.invalid\")")
_STREETS = (
    "Rua das Acácias", "Av. Paulista", "Rua São José", "Av. das Nações", "Rua XV de Novembro",
)
_ERP_HEADERS = [
    "customer_id", "tax_id", "legal_name", "fiscal_address",
    "postal_code", "contact_email", "credit_limit", "updated_at",
]
_SUP_HEADERS = [
    "ticket_account_id", "legal_name", "contact_email", "phone", "postal_code", "updated_at",
]


@dataclass(frozen=True)
class GeneratedSourcesManifest:
    """Deterministic manifest describing generated synthetic hostile sources."""

    seed: int
    output_dir: Path
    entity_count: int
    formula_trap_count: int
    files: dict[str, str]


@dataclass(frozen=True)
class _SyntheticEntity:
    idx: int
    tax_id: str
    legal_name: str
    short_name: str
    email: str
    phone: str
    address: str
    postal_code: str
    credit_limit: Decimal


def _slug(text: str) -> str:
    cleaned = text.lower().translate(str.maketrans("áàâãéêíóôõúç", "aaaaeeiooouc"))
    return "".join(ch for ch in cleaned if ch.isalnum())


def _build_entities(seed: int, entity_count: int) -> list[_SyntheticEntity]:
    # Non-cryptographic deterministic PRNG for synthetic fixtures only (seed=42).
    rng = random.Random(seed)  # noqa: S311
    entities: list[_SyntheticEntity] = []
    for i in range(1, entity_count + 1):
        adj = _ADJECTIVES[(i - 1) % len(_ADJECTIVES)]
        noun = _NOUNS[((i - 1) // len(_ADJECTIVES) + rng.randrange(len(_NOUNS))) % len(_NOUNS)]
        suffix = _SUFFIXES[rng.randrange(len(_SUFFIXES))]
        digits = f"{10000000000000 + i * 7919 + rng.randrange(1000):014d}"[-14:]
        entities.append(
            _SyntheticEntity(
                idx=i,
                tax_id=f"SYNTHETIC_INVALID-{digits}",
                legal_name=f"{adj} {noun} {suffix}",
                short_name=f"{adj} {noun.split()[0]}",
                email=f"contato@{_slug(adj)}-{i}.invalid",
                phone=f"+55 11 9{1000 + i:04d}-{2000 + (i * 17) % 7000:04d}",
                address=f"{_STREETS[i % len(_STREETS)]}, {100 + i * 10}",
                postal_code=f"{1000 + (i * 13) % 8000:05d}-{100 + i:03d}",
                credit_limit=Decimal(f"{1250 + i * 345}.{(i * 37) % 100:02d}"),
            )
        )
    return entities


def _format_br_decimal(val: Decimal) -> str:
    return f"{val:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _write_csv_bytes(
    headers: list[str], rows: list[list[str]], *, delimiter: str, encoding: str
) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue().encode(encoding)


def generate_dirty_legacy_sources(
    output_dir: Path,
    shield: ClientPathShield,
    *,
    seed: int = 42,
    entity_count: int = 30,
) -> GeneratedSourcesManifest:
    """Generate deterministic dirty ERP/CRM/CSV fixtures outside protected repos."""
    if entity_count < 4:
        raise ValueError("entity_count must be >= 4 to include hostile test cases.")

    safe_dir = shield.assert_safe_output_path(output_dir)
    safe_dir.mkdir(parents=True, exist_ok=True)
    entities = _build_entities(seed, entity_count)
    trap_count = 0

    erp_rows: list[list[str]] = []
    pipe_rows: list[list[str]] = []
    support_rows: list[list[str]] = []
    crm_items: list[dict[str, str]] = []

    for pos, ent in enumerate(entities):
        legal_cp1252 = _FORMULA_TRAPS[pos] if pos < len(_FORMULA_TRAPS) else ent.legal_name
        if pos < len(_FORMULA_TRAPS):
            trap_count += 1
        credit_br = "N/A" if pos % 7 == 0 else _format_br_decimal(ent.credit_limit)
        erp_rows.append([
            f"ERP-{ent.idx:04d}", ent.tax_id, legal_cp1252, ent.address,
            ent.postal_code, ent.email, credit_br, "2026-11-01",
        ])

        credit_us = "-" if pos % 5 == 0 else (
            f"({ent.credit_limit:,.2f})" if pos % 6 == 0 else f"{ent.credit_limit:,.2f}"
        )
        pipe_rows.append([
            f"ERP-{ent.idx:04d}", ent.tax_id, ent.legal_name, ent.address,
            ent.postal_code, ent.email, credit_us, "2026-11-02",
        ])

        crm_items.append({
            "account_id": f"CRM-{ent.idx:04d}",
            "tax_id": ent.tax_id if pos % 4 != 0 else "",
            "legal_name": ent.legal_name.replace("LTDA", "Ltda.").replace("S/A", "S.A."),
            "contact_email": ent.email,
            "phone": ent.phone,
            "fiscal_address": ent.address,
            "postal_code": ent.postal_code,
            "credit_limit": f"{ent.credit_limit:.2f}",
            "updated_at": "2026-11-05",
        })
        support_rows.append([
            f"SUP-{ent.idx:04d}", ent.short_name, ent.email,
            ent.phone, ent.postal_code, "2026-11-06",
        ])

    page_size = max(2, len(crm_items) // 3)
    pages: list[dict[str, object]] = []
    for page_idx, start in enumerate(range(0, len(crm_items), page_size), start=1):
        chunk = crm_items[start : start + page_size]
        # Intentional boundary overlap on page 2 to test deduplication in Phase 01.
        if page_idx == 2 and start > 0:
            chunk = [crm_items[start - 1], *chunk]
        next_cur = f"cur-{page_idx + 1}" if start + page_size < len(crm_items) else None
        pages.append({
            "page": page_idx, "cursor": f"cur-{page_idx}", "next_cursor": next_cur, "items": chunk,
        })

    payloads: dict[str, bytes] = {
        "erp_customers_cp1252.csv": _write_csv_bytes(
            _ERP_HEADERS, erp_rows, delimiter=";", encoding="cp1252"
        ),
        "erp_customers_utf8bom_pipe.csv": _write_csv_bytes(
            _ERP_HEADERS, pipe_rows, delimiter="|", encoding="utf-8-sig"
        ),
        "support_sheet.csv": _write_csv_bytes(
            _SUP_HEADERS, support_rows, delimiter=",", encoding="utf-8"
        ),
        "crm_accounts_pages.json": (
            json.dumps({"seed": seed, "pages": pages}, indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8"),
    }

    digests: dict[str, str] = {}
    for fname, raw in payloads.items():
        target = shield.resolve_safe_file(safe_dir, fname)
        target.write_bytes(raw)
        digests[fname] = hashlib.sha256(raw).hexdigest()

    return GeneratedSourcesManifest(
        seed=seed,
        output_dir=safe_dir,
        entity_count=entity_count,
        formula_trap_count=trap_count,
        files=digests,
    )
