"""Deterministic 6,000-record noisy B2B benchmark dataset generator (seed=42, zero PII)."""

from __future__ import annotations

import random
from dataclasses import dataclass

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.resolution.models import record_key

_ROOTS = (
    "Atlântica", "Bandeirante", "Catarinense", "Delta", "Estrela",
    "Fluminense", "Gaúcha", "Horizonte", "Imperatriz", "Jaguariúna",
    "Litorânea", "Mineira", "Norte", "Oceânica", "Paulista",
    "Planalto", "Serrana", "Sulina", "Tropical", "Valença",
)
_SECTORS = (
    "Engenharia", "Logística", "Metalúrgica", "Distribuição",
    "Alimentos", "Tecnologia", "Química", "Transportes",
)
_SUFFIXES = ("LTDA", "S/A", "ME", "EPP")
_ASCII_MAP = str.maketrans("áàâãéêíóôõúçÁÀÂÃÉÊÍÓÔÕÚÇ", "aaaaeeioooucAAAAEEIOOOUC")


@dataclass(frozen=True)
class BenchmarkDataset:
    """Deterministic multi-source benchmark dataset with ground-truth entity labels."""

    seed: int
    entity_count: int
    records: tuple[CanonicalSourceRecord, ...]
    ground_truth_entity_by_key: dict[str, int]


def _inject_single_typo(word: str, rng: random.Random) -> str:
    if len(word) <= 4:
        return word
    pos = rng.randrange(1, len(word) - 1)
    return word[:pos] + word[pos + 1 :]


def build_er_benchmark_dataset(
    *, entity_count: int = 2000, seed: int = 42
) -> BenchmarkDataset:
    """Build 3 noisy records per synthetic entity (6,000 records by default, zero PII)."""
    # Non-cryptographic deterministic PRNG for synthetic benchmark fixtures (seed=42).
    rng = random.Random(seed)  # noqa: S311
    records: list[CanonicalSourceRecord] = []
    truth: dict[str, int] = {}

    for idx in range(1, entity_count + 1):
        root = _ROOTS[(idx - 1) % len(_ROOTS)]
        sector = _SECTORS[rng.randrange(len(_SECTORS))]
        suffix = _SUFFIXES[rng.randrange(len(_SUFFIXES))]
        tag = f"V{idx:04d}"
        digits = f"{10000000000000 + idx * 7919 + rng.randrange(997):014d}"[-14:]
        tax_id = f"SYNTHETIC_INVALID-{digits}"
        slug = root.lower().translate(_ASCII_MAP)
        domain = f"{slug}-{idx:04d}.invalid"
        postal = f"{10000 + (idx * 37) % 89999:05d}-{100 + idx % 899:03d}"
        street_num = 100 + idx
        address = f"Av. Paulista, {street_num}"
        credit = f"{2000 + idx * 15}.{(idx * 19) % 100:02d}00"

        erp_rec = CanonicalSourceRecord(
            source_id="erp_customers_csv",
            source_record_id=f"ERP-{idx:05d}",
            payload={
                "customer_id": f"ERP-{idx:05d}",
                "tax_id": tax_id,
                "legal_name": f"{root} {tag} {sector} {suffix}",
                "fiscal_address": address,
                "postal_code": postal,
                "contact_email": f"contato@{domain}",
                "credit_limit": credit,
                "updated_at": "2026-11-01",
            },
            detected_encoding="cp1252",
        )

        crm_root = root.translate(_ASCII_MAP)
        crm_sector = _inject_single_typo(sector, rng) if rng.random() < 0.15 else sector
        crm_suffix = suffix.replace("LTDA", "Ltda.").replace("S/A", "S.A.")
        crm_rec = CanonicalSourceRecord(
            source_id="crm_accounts_rest",
            source_record_id=f"CRM-{idx:05d}",
            payload={
                "account_id": f"CRM-{idx:05d}",
                "tax_id": None if rng.random() < 0.10 else tax_id,
                "legal_name": f"{crm_root} {tag} {crm_sector} {crm_suffix}",
                "fiscal_address": f"Av Paulista {street_num}",
                "postal_code": postal,
                "contact_email": f"vendas@{domain}",
                "phone": f"+55 11 9{1000 + idx % 8999:04d}-{1000 + (idx * 13) % 8999:04d}",
                "credit_limit": credit,
                "updated_at": "2026-11-05",
            },
        )

        sup_root = _inject_single_typo(root, rng) if rng.random() < 0.05 else root
        sup_email = None if rng.random() < 0.05 else f"suporte@{domain}"
        sup_rec = CanonicalSourceRecord(
            source_id="support_sheet_csv",
            source_record_id=f"SUP-{idx:05d}",
            payload={
                "ticket_account_id": f"SUP-{idx:05d}",
                "legal_name": f"{sup_root} {tag}",
                "contact_email": sup_email,
                "postal_code": postal,
                "updated_at": "2026-11-06",
            },
        )

        for rec in (erp_rec, crm_rec, sup_rec):
            records.append(rec)
            truth[record_key(rec)] = idx

    rng.shuffle(records)
    return BenchmarkDataset(
        seed=seed,
        entity_count=entity_count,
        records=tuple(records),
        ground_truth_entity_by_key=truth,
    )
