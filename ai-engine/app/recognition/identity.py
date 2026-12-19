"""Gallery matching and per-track identity resolution.

Safety rules
------------
* A face is a *vote* for an employee only if similarity ≥ FACE_ACCEPT_SIMILARITY **and** it
  beats the second-best employee by FACE_MIN_MARGIN.
* An identity is CONFIRMED only after FACE_MIN_VOTES consistent votes and no votes for a
  different employee. Conflicts are never auto-resolved.
* Anything weaker is at most a *candidate*: it is sent with identity_confidence < 0.80 and
  review_status=PENDING_REVIEW, so the backend stores it unassigned for human review.
* Confidence mapping (sent to the backend, whose default auto-accept threshold is 0.80):
  similarity ≥ accept → 0.80…1.00, suggest ≤ similarity < accept → 0.50…0.79.
"""

import threading
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np


@dataclass
class MatchResult:
    employee_id: uuid.UUID
    similarity: float
    second_best: float


class Gallery:
    """In-memory templates of ENROLLED employees (loaded from the encrypted store)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._employees: list[uuid.UUID] = []
        self._templates: list[np.ndarray] = []  # per employee (n, d) incl. mean template

    def replace(self, templates: dict[uuid.UUID, np.ndarray]) -> None:
        employees, mats = [], []
        for emp, emb in templates.items():
            emb = np.atleast_2d(emb).astype(np.float32)
            mean = emb.mean(axis=0)
            mean /= np.linalg.norm(mean) + 1e-9
            employees.append(emp)
            mats.append(np.vstack([emb, mean]))
        with self._lock:
            self._employees, self._templates = employees, mats

    def __len__(self) -> int:
        return len(self._employees)

    def match(self, embedding: np.ndarray, exclude: uuid.UUID | None = None) -> MatchResult | None:
        with self._lock:
            employees, templates = list(self._employees), list(self._templates)
        scores = [(emp, float(np.max(t @ embedding))) for emp, t in zip(employees, templates) if emp != exclude]
        if not scores:
            return None
        scores.sort(key=lambda s: s[1], reverse=True)
        second = scores[1][1] if len(scores) > 1 else -1.0
        return MatchResult(employee_id=scores[0][0], similarity=scores[0][1], second_best=second)


def map_similarity(sim: float, accept: float, suggest: float) -> float:
    if sim >= accept:
        return round(0.80 + 0.20 * min(1.0, (sim - accept) / max(1e-6, 0.75 - accept)), 4)
    if sim >= suggest:
        return round(0.50 + 0.29 * (sim - suggest) / max(1e-6, accept - suggest), 4)
    return round(max(0.0, 0.5 * sim / max(suggest, 1e-6)), 4)


@dataclass
class IdentityThresholds:
    accept: float = 0.42
    suggest: float = 0.30
    margin: float = 0.05
    min_votes: int = 2
    unknown_min_faces: int = 3


@dataclass
class IdentityDecision:
    employee_id: uuid.UUID | None
    identity_confidence: float | None
    review_hint: str | None  # "PENDING_REVIEW" or None
    status: str  # CONFIRMED | CANDIDATE | CONFLICT | UNKNOWN | NONE


@dataclass
class IdentityResolver:
    th: IdentityThresholds
    votes: Counter = field(default_factory=Counter)
    vote_sims: dict = field(default_factory=lambda: defaultdict(list))
    best_suggestion: tuple[uuid.UUID, float] | None = None
    faces_seen: int = 0
    unmatched_faces: int = 0
    last_check: float = 0.0

    def observe(self, match: MatchResult | None) -> None:
        self.faces_seen += 1
        if match is None:
            self.unmatched_faces += 1
            return
        th = self.th
        if match.similarity >= th.accept and match.similarity - match.second_best >= th.margin:
            self.votes[match.employee_id] += 1
            self.vote_sims[match.employee_id].append(match.similarity)
        elif match.similarity >= th.suggest:
            if self.best_suggestion is None or match.similarity > self.best_suggestion[1]:
                self.best_suggestion = (match.employee_id, match.similarity)
        else:
            self.unmatched_faces += 1

    @property
    def confirmed(self) -> bool:
        return self.decision().status == "CONFIRMED"

    @property
    def is_unknown(self) -> bool:
        """Enough good faces were seen and none resembled any enrolled employee."""
        return (self.faces_seen >= self.th.unknown_min_faces and not self.votes
                and self.best_suggestion is None and self.unmatched_faces == self.faces_seen)

    def decision(self) -> IdentityDecision:
        th = self.th
        if self.votes:
            (top, top_votes), *rest = self.votes.most_common()
            mean_sim = float(np.mean(self.vote_sims[top]))
            if rest:  # votes for more than one employee
                return IdentityDecision(top, min(map_similarity(mean_sim, th.accept, th.suggest), 0.79),
                                        "PENDING_REVIEW", "CONFLICT")
            if top_votes >= th.min_votes:
                return IdentityDecision(top, map_similarity(mean_sim, th.accept, th.suggest), None, "CONFIRMED")
            return IdentityDecision(top, min(map_similarity(mean_sim, th.accept, th.suggest), 0.79),
                                    "PENDING_REVIEW", "CANDIDATE")
        if self.best_suggestion is not None:
            emp, sim = self.best_suggestion
            return IdentityDecision(emp, min(map_similarity(sim, th.accept, th.suggest), 0.79),
                                    "PENDING_REVIEW", "CANDIDATE")
        if self.is_unknown:
            return IdentityDecision(None, None, None, "UNKNOWN")
        return IdentityDecision(None, None, None, "NONE")
