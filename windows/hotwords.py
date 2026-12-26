"""Bounded, local hints. The model receives dictionary spellings and weights only."""

import re
from pathlib import Path
import time
import math
from collections import Counter, deque


def starter_words():
    # Packaged desktop app, source checkout, or the standalone mobile module.
    root = Path(__file__).resolve().parent
    path = root / "lab.txt"
    if not path.is_file():
        path = root.parent / "shared" / "lab.txt"
    if not path.is_file():
        return ()
    return tuple(path.read_text(encoding="utf-8").splitlines())


STARTER = starter_words()
# Only match the spelling actually seen. Do not turn millimetres into millimolar.
UNIT_KEYS = frozenset("mm nm pm um μm cm ml μl ul nl mg ng pg μg ug mv mw ms min".split())

MAX_TERMS = 30
BUDGET = 200
DAY = 86400
VALID = re.compile(r"[\w .+#'-]{2,32}")
# Coarse cold-start profiles. Never introduce a spelling not in the user's lexicon.
PROFILES = (
    (
        r"\b(?:codex|pycharm|code|terminal|powershell|github|git|python|vscode)\b|代码|开发|编程",
        r"(?:\.\w{1,6}$|\b(?:api|git\w*|python|codex|cli|sql|timeout|json|node|docker|readme)\b|[_/]|tool call)",
    ),
    (
        r"\b(?:pubmed|zotero|biorxiv|igv|genome|protein|rna|dna|seq)\b|论文|基因|生物|测序|实验",
        r"(?:(?i:rna|dna|gene|seq|protein|splice|splicing|buffer)|[A-Z]{3,}\d{1,3})",
    ),
    (
        r"\b(?:powerpnt|powerpoint|winword|excel|wps|keynote|office)\b|幻灯片|演示文稿",
        r"(?:docx?|pptx?|pdf|xlsx?|slides?|word|office|keynote)",
    ),
    (
        r"\b(?:chatgpt|claude|gemini|copilot|codex|ollama)\b|大模型|人工智能",
        r"(?:gpt|llm|claude|gemini|deepseek|qwen|ollama|agent|codex|anthropic)",
    ),
)
PROFILES = [
    (re.compile(a, re.I), re.compile(b, re.I if i != 1 else 0)) for i, (a, b) in enumerate(PROFILES)
]


def units(term):
    # Conservative request-size proxy. Not a claim about vendor tokenization.
    return len(term.encode("utf8")) + 3


def bounded(candidates):
    picked = {}
    left = BUDGET
    for term, weight in candidates:
        cost = units(term)
        if term in picked or cost > left or not VALID.fullmatch(term) or term.isdecimal():
            continue
        picked[term] = max(1, min(4, int(weight)))
        left -= cost
        if len(picked) >= MAX_TERMS or left < 5:
            break
    return picked


def latin(ch):
    return ch.isascii() and (ch.isalnum() or ch == "_")


class Lexicon:
    def __init__(self, words):
        self.trie = {}
        self.profiles = [[] for _ in PROFILES]
        self.terms = {}
        for term, _ in words:
            term = term.strip()
            if not VALID.fullmatch(term) or term.isdecimal() or term.casefold() in self.terms:
                continue
            self.terms[term.casefold()] = term
            node = self.trie
            for c in term.casefold():
                node = node.setdefault(c, {})
            node[None] = term
            for p, (_, expr) in zip(self.profiles, PROFILES):
                if len(p) < 48 and expr.search(term):
                    p.append(term)

    def match(self, text):
        # Walk from left to right, consuming only the longest complete match.
        # Keep the original spelling for units, including after a number.
        original = text[-2800:]
        folded = original.casefold()
        s = folded if len(folded) == len(original) else original
        found = {}
        end = 0
        for i, c in enumerate(s):
            if i < end:
                continue
            c = c if s is folded else c.casefold()
            if c not in self.trie:
                continue
            joined = i and latin(c) and latin(s[i - 1])
            if joined and not s[i - 1].isdigit():
                continue
            node, best = self.trie, None
            for j in range(i, min(i + 36, len(s))):
                node = node.get(s[j] if s is folded else s[j].casefold())
                if not node:
                    break
                term = node.get(None)
                if not term or (latin(s[j]) and j + 1 < len(s) and latin(s[j + 1])):
                    continue
                unit = term.casefold() in UNIT_KEYS
                if (joined and not unit) or (unit and original[i:j + 1] != term):
                    continue
                best = term, j + 1
            if best:
                word, end = best
                found[word] = i
        return sorted(found, key=found.get, reverse=True)[:64]

    def scene(self, title):
        return list(
            dict.fromkeys(
                w
                for (trigger, _), words in zip(PROFILES, self.profiles)
                if trigger.search(title)
                for w in words
            )
        )


class Ranking:
    def __init__(self, words, starter=()):
        self.lex = Lexicon(words)
        self.starter = [w for w in starter if self.lex.terms.get(w.casefold()) == w]
        self.entries = deque()
        self.freq = Counter()
        self.superseded = {}
        self.last = {}
        self.edits = {}
        self.ranked = []
        self.recent = ()
        self.last_refresh = 0

    def suppress(self, removed, now):
        self.superseded = {w: t for w, t in self.superseded.items() if t > now}
        self.superseded.update((w, now + 1800) for w in removed)

    def observe(self, text, stamp, corrected=False):
        self.observe_terms(self.lex.match(text), stamp, corrected)

    def observe_terms(self, hits, stamp, corrected=False):
        if not hits:
            return
        self.entries.append((stamp, hits))
        self.freq.update(hits)
        for w in hits:
            self.superseded.pop(w, None)
            self.last[w] = stamp
            if corrected:
                self.edits[w] = stamp

    def refresh(self, now=None):
        now = time.time() if now is None else now
        while self.entries and self.entries[0][0] < now - 30 * DAY:
            _, terms = self.entries.popleft()
            self.freq.subtract(terms)
            for w in terms:
                if self.freq[w] <= 0:
                    self.freq.pop(w, None)
                    self.last.pop(w, None)
                    self.edits.pop(w, None)

        def score(w):
            age = max(0, now - self.last[w]) / DAY
            return math.log2(1 + self.freq[w]) / (1 + age / 5) + 2 * (
                now - self.edits.get(w, 0) < 7 * DAY
            )

        self.ranked = sorted(self.freq, key=lambda w: (-score(w), -self.last[w], w))[:48]
        self.recent = tuple(w for w in self.ranked if now - self.last[w] < 1800)[:10]
        self.last_refresh = now

    def select(self, title="", visible="", now=None):
        # Snapshot lists are immutable during selection. No scans over unrelated words.
        now = time.time() if now is None else now
        visible_hits = self.lex.match(title[:350] + "\n" + visible[-2300:]) if title or visible else []
        scene = self.lex.scene(title[:350]) if title else []
        ranked = [w for w in self.ranked if now - self.last.get(w, 0) < 30 * DAY]
        confirmed = [w for w in ranked if now - self.edits.get(w, 0) < 7 * DAY]
        recent = [w for w in self.recent if now - self.last.get(w, 0) < 1800]
        scene.sort(key=lambda w: ranked.index(w) if w in ranked else 99)
        groups = [(confirmed[:6], 4), (visible_hits, 4), (recent, 3), (scene[:12], 2), (ranked[:22], 2)]
        if not (ranked or visible_hits or scene):
            groups.append((self.starter[:6], 2))
        excluded = self.superseded
        return bounded((term, weight) for pool, weight in groups for term in pool
                       if not excluded or excluded.get(term, 0) <= now)
