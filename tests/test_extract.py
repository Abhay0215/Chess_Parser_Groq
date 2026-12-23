"""Tests for POST /api/extract. Run with: python -m pytest

The first test reads a made-up scoresheet through Groq and is skipped when GROQ_API_KEY is not set.
The others imitate Groq's replies, so they need no key.
"""
import os
import subprocess
import sys
from pathlib import Path

import groq
import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.services.groq_service import MAX_IMAGE_BYTES, groq_service
from main import app

ROOT = Path(__file__).parent.parent
SCORESHEET = Path(__file__).parent / "fixtures" / "made_up_scoresheet.jpg"
MOVES = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6", "O-O", "Be7", "Re1", "b5"]


def upload(image=None):
    image = SCORESHEET.read_bytes() if image is None else image
    return TestClient(app).post("/api/extract", files={"file": ("scoresheet.jpg", image, "image/jpeg")})


@pytest.fixture
def fake_groq(monkeypatch):
    """Makes Groq answer with a fixed error, and collects the requests it was sent."""
    requests = []

    def answer_with(status, message):
        def reply(request):
            requests.append(request)
            return httpx.Response(status, json={"error": {"message": message}})

        http_client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
        monkeypatch.setattr(groq_service, "client", groq.AsyncGroq(api_key="test", max_retries=0, http_client=http_client))
        return requests

    return answer_with


@pytest.mark.skipif(not settings.GROQ_API_KEY, reason="GROQ_API_KEY is not set")
def test_reads_the_made_up_scoresheet():
    response = upload()

    assert response.status_code == 200, response.text
    assert response.json()["moves"] == MOVES


def test_model_name_comes_from_the_environment():
    def model_name(value):
        code = "from app.core.config import settings; print(settings.MODEL_NAME)"
        env = {**os.environ, "GROQ_MODEL": value}
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout.strip()

    assert model_name("vendor/next-model") == "vendor/next-model"
    assert model_name("") != ""  # A blank setting falls back to the default.


@pytest.mark.parametrize("groq_status, groq_message, status, friendly", [
    (404, "The model `x` does not exist or you do not have access to it.", 503, "unavailable right now"),
    (400, "messages[0].content must be a string", 503, "unavailable right now"),  # A model that cannot take images.
    (401, "Invalid API Key", 503, "unavailable right now"),
    (429, "Rate limit reached for model `x` in organization `org_x`", 429, "try again in a few minutes"),
    (400, "invalid image data", 400, "JPG or PNG"),
    (400, "Image too large - images can contain at most 33177600 pixels.", 413, "too large"),
    (413, "Request Entity Too Large", 413, "too large"),
])
def test_groq_errors_become_friendly_messages(fake_groq, monkeypatch, groq_status, groq_message, status, friendly):
    monkeypatch.setattr(settings, "MODEL_NAME", "vendor/next-model")
    requests = fake_groq(groq_status, groq_message)

    response = upload()

    assert b'"vendor/next-model"' in requests[0].content
    assert response.status_code == status
    assert friendly in response.json()["detail"]
    assert groq_message not in response.text


def test_oversized_photo_is_refused_before_calling_groq(fake_groq):
    requests = fake_groq(500, "should not be called")

    response = upload(b"\0" * (MAX_IMAGE_BYTES + 1))

    assert response.status_code == 413
    assert requests == []
