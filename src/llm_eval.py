"""Scoring helpers for Part 3 (LLM and baselines vs gold)."""
import pandas as pd

from .cohort import build_cohorts, build_rx_class, definition_counts
from .drug_classes import DIABETES_MED_CLASSES, OTHER


def drug_gold_table(con, ndc_classes: dict[str, set[str]],
                    ndc_all_uses: dict[str, set[str]] | None = None) -> pd.DataFrame:
    """One row per distinct drug string that has at least one RxNav-classified NDC.
    gold    = union of the (named) classes of all its NDCs: the strict label.
    lenient = gold plus every other ATC use of the same ingredients, 'other' included (see
              gold_ndc_classes(all_uses=True)): accepts e.g. 'other' for topical lidocaine.
    n_orders = how often the string is ordered."""
    rx = con.execute("select drug, ndc from prescriptions where drug is not null").df()
    rx["cls"] = rx.ndc.map(ndc_classes)
    rx["all"] = rx.ndc.map(ndc_all_uses or {})
    n_orders = rx.groupby("drug").size()
    rx = rx.dropna(subset=["cls"])
    union = lambda s: set().union(*[x for x in s if isinstance(x, set)])
    gold = rx.groupby("drug").agg(gold=("cls", union), lenient=("all", union)).reset_index()
    gold["lenient"] = [g | l for g, l in zip(gold.gold, gold.lenient)]
    gold["n_orders"] = gold.drug.map(n_orders)
    return gold.sort_values("n_orders", ascending=False).reset_index(drop=True)


def _correct(pred, gold: set) -> bool:
    return pred in gold


def score_drugs(g: pd.DataFrame, methods=("llm", "keyword")) -> pd.DataFrame:
    named = g.gold.map(lambda s: s != {OTHER})
    dm = g.gold.map(lambda s: bool(s & (DIABETES_MED_CLASSES | {"insulin_rapid_short"})))
    rows = {}
    for m in methods:
        ok = pd.Series([_correct(p, s) for p, s in zip(g[m], g.gold)], index=g.index)
        ok_len = pd.Series([_correct(p, s) for p, s in zip(g[m], g.lenient)], index=g.index)
        rows[m] = {
            "strict: all strings": ok.mean(),
            "strict: named-class strings": ok[named].mean(),
            "strict: diabetes-drug strings": ok[dm].mean(),
            "lenient: all strings": ok_len.mean(),
            "errors (strict / lenient)": f"{int((~ok).sum())} / {int((~ok_len).sum())}",
            "unparsed / missing": g[m].isna().mean(),
        }
    out = pd.DataFrame(rows).T
    n = {"strict: all strings": len(g), "lenient: all strings": len(g),
         "strict: named-class strings": int(named.sum()), "strict: diabetes-drug strings": int(dm.sum())}
    out.columns = [f"{c} (n={n[c]})" if c in n else c for c in out.columns]
    return out.map(lambda v: round(v, 3) if isinstance(v, float) else v)


def confusion(g: pd.DataFrame, method: str) -> pd.DataFrame:
    """Rows: gold class (first one if several, named preferred), columns: predicted. Only classes
    that appear, to keep it readable."""
    first = g.gold.map(lambda s: sorted(s - {OTHER})[0] if s - {OTHER} else OTHER)
    pred = g[method].fillna("(none)")
    # a multi-class string predicted as one of its gold classes counts on the diagonal
    first = [p if p in s else f for p, s, f in zip(pred, g.gold, first)]
    return pd.crosstab(pd.Series(first, name="gold"), pd.Series(pred.values, name=method))


def errors(g: pd.DataFrame, lenient: bool = True) -> pd.DataFrame:
    """Strings the LLM or the keyword baseline got wrong (lenient scoring by default: errors that
    remain after accepting any ATC use of the ingredient), with both answers."""
    col = "lenient" if lenient else "gold"
    e = g.copy()
    e["llm_ok"] = [_correct(p, s) for p, s in zip(e.llm, e[col])]
    e["kw_ok"] = [_correct(p, s) for p, s in zip(e.keyword, e[col])]
    e = e[~e.llm_ok | ~e.kw_ok]
    for c in ["gold", "lenient"]:
        e[c] = e[c].map(lambda s: ", ".join(sorted(s)))
    return e[["drug", "n_orders", "gold", "lenient", "llm", "llm_ok", "keyword", "kw_ok"]].sort_values(
        ["llm_ok", "n_orders"], ascending=[True, False]).reset_index(drop=True)


def reference_artifacts(g: pd.DataFrame) -> pd.DataFrame:
    """Strings where the LLM misses the strict gold but matches another ATC use of the ingredient:
    mostly the reference mapping, not the LLM, being wrong for this purpose."""
    m = [not _correct(p, s) and _correct(p, l) for p, s, l in zip(g.llm, g.gold, g.lenient)]
    e = g[m].copy()
    for c in ["gold", "lenient"]:
        e[c] = e[c].map(lambda s: ", ".join(sorted(s)))
    return e[["drug", "n_orders", "gold", "lenient", "llm"]].reset_index(drop=True)


def cohort_with(con, ndc_classes=None, drug_classes=None):
    t2d = build_cohorts(con, build_rx_class(con, ndc_classes=ndc_classes, drug_classes=drug_classes))
    return definition_counts(t2d), t2d[["subject_id", "def2_codes_evidence", "def3_evidence_no_code", "diabetes_drugs"]].copy()


def score_ccsr(dx: pd.DataFrame, methods=("llm", "tfidf")) -> pd.DataFrame:
    rows = {}
    for m in methods:
        rows[m] = {"strict (default category)": (dx[m] == dx.ccsr_gold).mean(),
                   "lenient (any assigned category)": pd.Series([p in a for p, a in zip(dx[m], dx.ccsr_all)]).mean(),
                   "unparsed / missing": dx[m].isna().mean()}
    out = pd.DataFrame(rows).T.round(3)
    out.columns = [f"{c} (n={len(dx)})" if "missing" not in c else c for c in out.columns]
    return out


def ccsr_disagreements(dx: pd.DataFrame, cats: dict[str, str]) -> pd.DataFrame:
    d = dx[dx.llm != dx.ccsr_gold].copy()
    d["lenient_ok"] = [p in a for p, a in zip(d.llm, d.ccsr_all)]
    d["gold_desc"] = d.ccsr_gold.map(cats)
    d["llm_desc"] = d.llm.map(cats)
    return d[["icd_code", "description", "ccsr_gold", "gold_desc", "llm", "llm_desc", "lenient_ok"]].sort_values(
        "lenient_ok").reset_index(drop=True)
