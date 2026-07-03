"""
fuzzy_match.py
--------------
Small helper module that gives the chatbot "spelling mistakes don't
matter" behaviour. Uses only the Python standard library (difflib)
so there is nothing extra to install.
"""

import difflib
import re


def clean(text):
    """Lowercase + collapse whitespace + strip punctuation (keep letters/spaces)."""
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def best_match(query, candidates, cutoff=0.6):
    """
    Return the best-matching candidate (original casing preserved) for
    `query`, or None if nothing is close enough.

    candidates: list of strings to match against (e.g. all display names)
    """
    if not query:
        return None
    q = clean(query)
    lookup = {clean(c): c for c in candidates}

    # 1. exact match after cleaning
    if q in lookup:
        return lookup[q]

    # 2. substring match (handles partial names like just "ali")
    substr_hits = [orig for key, orig in lookup.items() if q in key or key in q]
    if len(substr_hits) == 1:
        return substr_hits[0]

    # 3. fuzzy match on the whole string
    close = difflib.get_close_matches(q, lookup.keys(), n=1, cutoff=cutoff)
    if close:
        return lookup[close[0]]

    return None


def best_name_in_text(text, names):
    """
    Search a free-form sentence for the best matching known name.
    Tries the full remainder first, then sliding windows of 1-3 words,
    so "tel me abot ahamd junaid" still finds "Ahmad Junaid".
    """
    text = clean(text)
    if not text:
        return None

    # try whole string first
    direct = best_match(text, names, cutoff=0.55)
    if direct:
        return direct

    words = text.split()
    best, best_ratio = None, 0.0
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            window = " ".join(words[i:i + size])
            match = best_match(window, names, cutoff=0.6)
            if match:
                ratio = difflib.SequenceMatcher(None, clean(window), clean(match)).ratio()
                if ratio > best_ratio:
                    best, best_ratio = match, ratio
    return best


def best_keyword(query, keyword_map, cutoff=0.7):
    """
    keyword_map: dict of {intent_name: [keyword, keyword, ...]}
    Returns the intent_name whose keywords best match any word/phrase
    in `query`, or None.
    """
    q = clean(query)
    words = q.split()
    candidates = []
    for intent, keywords in keyword_map.items():
        for kw in keywords:
            candidates.append((kw, intent))

    all_kw = [c[0] for c in candidates]
    kw_to_intent = dict(candidates)

    # check every word and every 2-word window against every keyword
    spans = words + [" ".join(words[i:i + 2]) for i in range(len(words) - 1)]
    for span in spans:
        match = difflib.get_close_matches(span, all_kw, n=1, cutoff=cutoff)
        if match:
            return kw_to_intent[match[0]]
    return None