"""Phone-specific state. Only explicitly added words persist across restarts."""
import json
import os
import re
import time
from pathlib import Path

from hotwords import Ranking, DAY, VALID, bounded


class MobileHints:
    def __init__(self, folder):
        self.folder = Path(folder)
        base = list(json.loads((self.folder / "words.json").read_text()))
        seed = self.folder / "preferred.json"
        self.preferred = json.loads(seed.read_text()) if seed.exists() else []
        self.file = self.folder / "phone_words.json"
        self.added = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.base = base
        self.rank = self.rebuild()

    def rebuild(self):
        rank = Ranking((w, "") for w in [*self.added, *self.base])
        for w, stamp in sorted(self.added.items(), key=lambda p: p[1]):
            if stamp > time.time() - 7 * DAY:
                rank.observe_terms([w], stamp, corrected=True)
        rank.refresh()
        return rank

    def select(self):
        self.rank.refresh()
        choices = list(self.rank.select().items())
        choices.extend((w, 2) for w in self.preferred[:22] if self.rank.lex.terms.get(w.casefold()) == w)
        return bounded(choices)

    def remember(self, result):
        self.rank.observe(result, time.time())

    def confirm(self, word):
        word = word.strip()
        if (not VALID.fullmatch(word) or word.isdecimal() or len(word.split()) > 3
                or re.search(r"(?i)sk[-_]|gh[pousr]_|github_pat_|akia|bearer\b|eyJ|[0-9a-f]{16,}|\d{7,}", word)):
            return False
        word = self.rank.lex.terms.get(word.casefold(), word)
        if len(self.added) >= 2000 and word not in self.added:
            return False
        updated = {**self.added, word: time.time()}
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(updated, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        tmp.replace(self.file)
        self.added = updated
        # Preserve this process's recent, in-memory hits on vocabulary changes.
        fresh = self.rebuild()
        self.rank.lex = fresh.lex
        self.rank.observe_terms([word], updated[word], corrected=True)
        return True
