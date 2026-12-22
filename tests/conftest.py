import copy
from pathlib import Path

import pytest

from co_extract import pdf_text

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"


def choice(id_, confidence=0.9):
    return {"choice": id_, "confidence": confidence}


def value(v, evidence=None, confidence=0.9, source="text"):
    return {"value": v, "evidence": evidence, "source": source, "confidence": confidence}


class FakeLLM:
    """Stands in for the LLM. `answer(field, user_text, call_no)` returns that field's answer.

    Records every call: (user text, fields asked, number of images). Fields it has no answer for are
    left out of the reply, as a sloppy model would.
    """

    def __init__(self, answers=None, accepts_images=True):
        self.answers = answers or {}
        self.accepts_images = accepts_images
        self.calls = []

    def ask(self, system, user, shape, images=(), required=()):
        self.calls.append({"user": user, "asked": list(required), "images": len(images)})
        n = len(self.calls)
        fields = {}
        for f in required:
            a = self.answers.get(f)
            if callable(a):
                a = a(user, n)
            if a is not None:
                fields[f] = copy.deepcopy(a)
        return {"fields": fields}, bool(images) and self.accepts_images


@pytest.fixture
def co01():
    return pdf_text.load(SAMPLES / "CO-01.pdf")
