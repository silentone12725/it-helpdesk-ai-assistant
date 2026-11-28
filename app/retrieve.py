"""BM25 retrieval with relevance gates (score, applicability, category, trust).

Pure stdlib. Never raises: any internal failure returns a "none" result.
"""
import json
import math
import os
import re

THRESHOLD = 3.2  # default; caller passes the value from policy.yaml retrieval.threshold

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MIC_WORDS = {"microphone", "microphones", "mic", "mics", "audio", "sound", "voice"}
_STOP = {
    "the", "a", "an", "is", "are", "my", "on", "in", "to", "of", "and", "i", "it", "me",
    "for", "with", "at", "this", "that", "be", "so", "very", "not", "do", "does", "can",
    "you", "your", "am", "was", "have", "has", "keeps", "hai", "ka", "ki", "ko", "se",
}
_K1, _B = 1.5, 0.75


def _tok(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if w in _STOP:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


def load_kb(path="config/kb.json"):
    try:
        p = path if os.path.isabs(path) else os.path.join(_ROOT, path)
        if not os.path.exists(p) and os.path.exists(path):
            p = path
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data = data.get("articles", list(data.values()))
        return [a for a in data if isinstance(a, dict)]
    except Exception:
        return []


def _doc_text(a):
    kws = (a.get("applies_to") or {}).get("keywords") or []
    return " ".join([str(a.get("title") or ""), str(a.get("body") or ""), " ".join(map(str, kws))])


def _bm25_scores(query, kb):
    docs = [_tok(_doc_text(a)) for a in kb]
    n = len(docs)
    if not n:
        return []
    avgdl = (sum(len(d) for d in docs) / n) or 1.0
    df = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    q = set(_tok(query))
    scores = []
    for d in docs:
        tf = {}
        for t in d:
            tf[t] = tf.get(t, 0) + 1
        s = 0.0
        for t in q:
            f = tf.get(t)
            if not f:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * f * (_K1 + 1) / (f + _K1 * (1 - _B + _B * len(d) / avgdl))
        scores.append(s)
    return scores


def _main_cat(c):
    return (c or "").split(">")[0].strip().lower()


def _applicable(a, query, device):
    ap = a.get("applies_to") or {}
    kws = [str(k).lower() for k in (ap.get("keywords") or [])]
    ql = (query or "").lower()
    qtoks = set(_tok(query))
    if kws:
        hit = False
        for k in kws:
            if k in ql or (set(_tok(k)) and set(_tok(k)) <= qtoks):
                hit = True
                break
        if not hit:
            return False
    devs = [str(d).lower() for d in (ap.get("devices") or [])]
    if devs and (not device or str(device).lower() not in devs):
        return False
    return True


def _none(failures=None, candidates=None, score=0.0, aid=None):
    return {"article_id": aid, "score": float(score), "text": None, "mode": "none",
            "gate_failures": failures or [], "candidates": candidates or []}


def retrieve(query, category, device, kb, threshold=THRESHOLD):
    try:
        if not kb or not (query or "").strip():
            return _none(["score"])
        if threshold is None:
            threshold = THRESHOLD
        scores = _bm25_scores(query, kb)
        order = sorted(range(len(kb)), key=lambda i: scores[i], reverse=True)
        cands = [{"id": kb[i].get("id"), "score": round(scores[i], 3)} for i in order[:3]]
        best = order[0]
        # category as tiebreak only: among near-top scores prefer a compatible category
        if category:
            for i in order[:3]:
                if scores[i] >= 0.9 * scores[best] and _main_cat(kb[i].get("category")) == _main_cat(category):
                    best = i
                    break
        a = kb[best]
        sc = scores[best]
        fails = []
        if sc < float(threshold) or sc <= 0:
            fails.append("score")
        if not _applicable(a, query, device):
            fails.append("applicability")
        if category and _main_cat(a.get("category")) != _main_cat(category):
            fails.append("category")
        status = str(a.get("status") or "unknown").lower()
        text, mode = None, "none"
        if status == "trusted":
            text = a.get("body") or " ".join(a.get("steps") or []) or None
            mode = "full" if text else "none"
        elif status == "partial":
            if _MIC_WORDS & set(re.findall(r"[a-z0-9]+", query.lower())) and a.get("approved_excerpt"):
                text, mode = a["approved_excerpt"], "excerpt"
            else:
                fails.append("trust")
        else:
            fails.append("trust")
        if fails:
            text, mode = None, "none"
        return {"article_id": a.get("id"), "score": round(sc, 3), "text": text, "mode": mode,
                "gate_failures": fails, "candidates": cands}
    except Exception:
        return _none(["score"])

