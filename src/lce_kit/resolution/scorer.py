"""Explainable Fellegi-Sunter probabilistic pair scorer."""

from __future__ import annotations

from lce_kit.connectors.models import CanonicalSourceRecord
from lce_kit.resolution.blocker import (
    extract_email_domain,
    normalize_legal_name,
    normalize_postal,
    normalize_tax_root,
)
from lce_kit.resolution.models import DecisionTier, MatchDecision, record_key
from lce_kit.resolution.rules import FeatureWeight, SurvivorshipRules


def jaro_winkler(s1: str, s2: str) -> float:
    """Compute Jaro-Winkler similarity in [0.0, 1.0]."""
    if s1 == s2:
        return 1.0 if s1 else 0.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0
    match_dist = max(0, max(len1, len2) // 2 - 1)
    m1, m2 = [False] * len1, [False] * len2
    matches = 0
    for i in range(len1):
        for j in range(max(0, i - match_dist), min(i + match_dist + 1, len2)):
            if not m2[j] and s1[i] == s2[j]:
                m1[i] = m2[j] = True
                matches += 1
                break
    if matches == 0:
        return 0.0
    t = k = 0
    for i in range(len1):
        if m1[i]:
            while not m2[k]:
                k += 1
            if s1[i] != s2[k]:
                t += 1
            k += 1
    jaro = (matches / len1 + matches / len2 + (matches - t / 2) / matches) / 3.0
    prefix = 0
    for c1, c2 in zip(s1[:4], s2[:4], strict=False):
        if c1 != c2:
            break
        prefix += 1
    return jaro + prefix * 0.1 * (1.0 - jaro)


def token_jaccard(s1: str, s2: str) -> float:
    """Compute token-level Jaccard similarity in [0.0, 1.0]."""
    t1 = set(s1.split())
    t2 = set(s2.split())
    if not t1 or not t2:
        return 0.0
    return len(t1 & t2) / len(t1 | t2)


class FellegiSunterScorer:
    """Scores candidate record pairs with per-attribute contributions."""

    def __init__(self, rules: SurvivorshipRules) -> None:
        self._rules = rules

    def _weight(self, feature: str) -> FeatureWeight:
        return self._rules.weights.get(feature, FeatureWeight(0.1, -0.05))

    def score_pair(
        self, left: CanonicalSourceRecord, right: CanonicalSourceRecord
    ) -> MatchDecision:
        """Compute normalized Fellegi-Sunter score and decision tier."""
        lp, rp = left.payload, right.payload
        contributions: dict[str, float] = {}
        max_possible = 0.0

        tax_l, tax_r = normalize_tax_root(lp.get("tax_id")), normalize_tax_root(rp.get("tax_id"))
        if tax_l and tax_r:
            w = self._weight("tax_id_root")
            max_possible += w.match_weight
            contributions["tax_id_root"] = round(
                w.match_weight if tax_l == tax_r else w.mismatch_penalty, 4
            )

        nl = (
            ""
            if "legal_name" in left.neutralized_fields
            else normalize_legal_name(lp.get("legal_name"), self._rules.legal_suffixes)
        )
        nr = (
            ""
            if "legal_name" in right.neutralized_fields
            else normalize_legal_name(rp.get("legal_name"), self._rules.legal_suffixes)
        )
        if nl and nr:
            w_jw = self._weight("legal_name_jw")
            jw = jaro_winkler(nl, nr)
            max_possible += w_jw.match_weight
            if jw >= 0.85:
                c_jw = w_jw.match_weight * jw
            elif jw <= 0.55:
                c_jw = w_jw.mismatch_penalty
            else:
                c_jw = w_jw.match_weight * ((jw - 0.55) / 0.30) * 0.5
            contributions["legal_name_jw"] = round(c_jw, 4)

            w_jac = self._weight("token_jaccard")
            jac = token_jaccard(nl, nr)
            max_possible += w_jac.match_weight
            if jac >= 0.5:
                c_jac = w_jac.match_weight * jac
            elif jac == 0.0:
                c_jac = w_jac.mismatch_penalty
            else:
                c_jac = w_jac.match_weight * jac * 0.5
            contributions["token_jaccard"] = round(c_jac, 4)

        dom_l = extract_email_domain(lp.get("contact_email"))
        dom_r = extract_email_domain(rp.get("contact_email"))
        if dom_l and dom_r:
            w_dom = self._weight("email_domain")
            max_possible += w_dom.match_weight
            contributions["email_domain"] = round(
                w_dom.match_weight if dom_l == dom_r else w_dom.mismatch_penalty, 4
            )

        pc_l = normalize_postal(lp.get("postal_code"))
        pc_r = normalize_postal(rp.get("postal_code"))
        fa_l = (lp.get("fiscal_address") or "").strip()
        fa_r = (rp.get("fiscal_address") or "").strip()
        if pc_l and pc_r and fa_l and fa_r:
            w_pos = self._weight("postal_address")
            max_possible += w_pos.match_weight
            sim = jaro_winkler(f"{pc_l} {fa_l}".lower(), f"{pc_r} {fa_r}".lower())
            contributions["postal_address"] = round(
                w_pos.match_weight * sim if sim >= 0.80 else w_pos.mismatch_penalty, 4
            )
        elif pc_l and pc_r:
            w_pos = self._weight("postal_address")
            max_possible += w_pos.match_weight
            contributions["postal_address"] = round(
                w_pos.match_weight if pc_l == pc_r else w_pos.mismatch_penalty, 4
            )

        raw_sum = sum(contributions.values())
        score = round(max(0.0, min(1.0, raw_sum / max_possible)), 4) if max_possible > 0 else 0.0

        if score >= self._rules.t_high:
            tier = DecisionTier.AUTO_MERGE
        elif score >= self._rules.t_low:
            tier = DecisionTier.HITL_STEWARD_REVIEW
        else:
            tier = DecisionTier.NON_MATCH

        return MatchDecision(
            left_key=record_key(left),
            right_key=record_key(right),
            score=score,
            feature_contributions=contributions,
            decision_tier=tier,
        )
