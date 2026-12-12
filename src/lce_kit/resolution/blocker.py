"""Multi-pass blocking engine avoiding O(N^2) entity comparisons."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.resolution.models import BlockingStats

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def normalize_legal_name(name: str | None, legal_suffixes: Sequence[str]) -> str:
    """Fold accents, strip punctuation, and remove corporate legal suffixes."""
    if not name:
        return ""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    suffix_set = {s.replace(".", "").replace("/", "").lower() for s in legal_suffixes}
    cleaned_tokens: list[str] = []
    for raw_tok in folded.lower().split():
        compact = _NON_ALNUM_RE.sub("", raw_tok)
        if not compact or compact in suffix_set:
            continue
        cleaned_tokens.extend(_NON_ALNUM_RE.sub(" ", raw_tok).split())
    return " ".join(t for t in cleaned_tokens if t not in suffix_set)


def normalize_tax_root(tax_id: str | None) -> str:
    """Extract normalized root digits from synthetic tax identifiers."""
    if not tax_id:
        return ""
    digits = "".join(ch for ch in tax_id if ch.isdigit())
    return digits[:8] if len(digits) >= 6 else ""


def extract_email_domain(email: str | None) -> str:
    """Extract lowercase domain from contact_email."""
    if not email or "@" not in email:
        return ""
    return email.strip().lower().rsplit("@", 1)[-1]


def normalize_postal(postal: str | None) -> str:
    """Extract first 5 digits from postal_code."""
    if not postal:
        return ""
    digits = "".join(ch for ch in postal if ch.isdigit())
    return digits[:5]


class MultiPassBlocker:
    """Generates candidate index pairs across 3 complementary blocking passes."""

    def __init__(self, legal_suffixes: Sequence[str], *, max_block_size: int = 50) -> None:
        self._suffixes = tuple(legal_suffixes)
        self._max_block_size = max_block_size

    def _keys_for_record(self, rec: CanonicalSourceRecord) -> tuple[str, ...]:
        p = rec.payload
        keys: list[str] = []

        tax_root = normalize_tax_root(p.get("tax_id"))
        if tax_root:
            keys.append(f"tax:{tax_root}")

        norm_name = normalize_legal_name(p.get("legal_name"), self._suffixes)
        tokens = norm_name.split()
        if len(tokens) >= 2:
            keys.append(f"name:{tokens[0][:6]}_{tokens[1][:4]}")
        elif tokens:
            keys.append(f"name:{tokens[0][:6]}")

        domain = extract_email_domain(p.get("contact_email"))
        postal = normalize_postal(p.get("postal_code"))
        if domain and postal:
            keys.append(f"ep:{domain}|{postal}")
        elif domain:
            keys.append(f"dom:{domain}")
        return tuple(keys)

    def generate_candidates(
        self, records: Sequence[CanonicalSourceRecord]
    ) -> tuple[list[tuple[int, int]], BlockingStats]:
        """Return deduplicated sorted candidate index pairs (i < j) and reduction metrics."""
        n = len(records)
        total_possible = n * (n - 1) // 2
        if n < 2:
            return [], BlockingStats(n, total_possible, 0, 1.0)

        blocks: dict[str, list[int]] = defaultdict(list)
        for idx, rec in enumerate(records):
            for key in self._keys_for_record(rec):
                blocks[key].append(idx)

        pairs: set[tuple[int, int]] = set()
        for indices in blocks.values():
            if 2 <= len(indices) <= self._max_block_size:
                for pos, left_i in enumerate(indices):
                    for right_j in indices[pos + 1 :]:
                        pairs.add((left_i, right_j) if left_i < right_j else (right_j, left_i))

        sorted_pairs = sorted(pairs)
        reduction = 1.0 - (len(sorted_pairs) / total_possible) if total_possible else 1.0
        return sorted_pairs, BlockingStats(
            n, total_possible, len(sorted_pairs), round(reduction, 6)
        )
