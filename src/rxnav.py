"""NDC -> RxNorm concept (RXCUI) -> ATC class, using the free NLM RxNav REST API.

Every response is cached in data/cache/ so the pipeline reruns without network access.
API docs: https://lhncbc.nlm.nih.gov/RxNav/APIs/
"""
import json
import time
from pathlib import Path

import requests

from .db import CACHE

BASE = "https://rxnav.nlm.nih.gov/REST"
# NLM asks clients to stay under 20 requests per second; 0.07 s between calls keeps us near 14.
PAUSE = 0.07


def _load(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True))


def _get(url: str, params: dict) -> dict:
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=20)
            r.raise_for_status()
            time.sleep(PAUSE)
            return r.json()
        except requests.RequestException:
            time.sleep(1 + attempt)
    return {}


def ndc_to_rxcui(ndc: str) -> str | None:
    """RXCUI for an 11-digit NDC. Old NDCs are no longer active, so fall back to the history."""
    st = _get(f"{BASE}/ndcstatus.json", {"ndc": ndc}).get("ndcStatus", {}) or {}
    if st.get("rxcui"):
        return st["rxcui"]
    for h in st.get("ndcHistory") or []:
        if h.get("activeRxcui") or h.get("originalRxcui"):
            return h.get("activeRxcui") or h.get("originalRxcui")
    return None


def rxcui_to_atc(rxcui: str) -> list[str]:
    """ATC level-4 class codes (e.g. A10BA Biguanides) for a drug concept, sorted, unique."""
    data = _get(f"{BASE}/rxclass/class/byRxcui.json", {"rxcui": rxcui, "relaSource": "ATC"})
    items = (data.get("rxclassDrugInfoList") or {}).get("rxclassDrugInfo") or []
    return sorted({i["rxclassMinConceptItem"]["classId"] for i in items})


def rxcui_names(rxcuis: list[str], cache_dir: Path = CACHE) -> dict[str, str]:
    """RxNorm normalized name of each concept, e.g. 'insulin glargine 100 UNT/ML ... [Lantus]'. Cached."""
    path = cache_dir / "rxnav_rxcui_name.json"
    cache = _load(path)
    for r in sorted(set(rxcuis) - set(cache)):
        cache[r] = (_get(f"{BASE}/rxcui/{r}/properties.json", {}).get("properties") or {}).get("name")
    _save(path, cache)
    return {r: cache.get(r) for r in rxcuis}


def lookup_ndcs(ndcs: list[str], cache_dir: Path = CACHE, verbose: bool = True) -> dict[str, list[str]]:
    """Map each NDC to its ATC level-4 classes ([] if RxNav has no class). Cached."""
    ndc_path, atc_path = cache_dir / "rxnav_ndc_rxcui.json", cache_dir / "rxnav_rxcui_atc.json"
    ndc_cache, atc_cache = _load(ndc_path), _load(atc_path)
    todo = [n for n in ndcs if n not in ndc_cache]
    for i, n in enumerate(todo):
        ndc_cache[n] = ndc_to_rxcui(n)
        if verbose and i % 100 == 0:
            print(f"ndc {i}/{len(todo)}")
            _save(ndc_path, ndc_cache)
    _save(ndc_path, ndc_cache)
    rxcuis = sorted({r for r in ndc_cache.values() if r} - set(atc_cache))
    for i, r in enumerate(rxcuis):
        atc_cache[r] = rxcui_to_atc(r)
        if verbose and i % 100 == 0:
            print(f"rxcui {i}/{len(rxcuis)}")
            _save(atc_path, atc_cache)
    _save(atc_path, atc_cache)
    return {n: atc_cache.get(ndc_cache.get(n) or "", []) for n in ndcs}
