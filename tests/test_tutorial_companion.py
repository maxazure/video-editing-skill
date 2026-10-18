import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "tutorial_companion.py"
sys.path.insert(0, str(ROOT / "scripts"))
import tutorial_companion  # noqa: E402


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg required"
)


def _sources(tmp_path):
    video = tmp_path / "tutorial.mp4"
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=160x120:r=10:d=1",
         "-f", "lavfi", "-i", "color=c=blue:s=160x120:r=10:d=1",
         "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(video)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    chapters = tmp_path / "chapters.json"
    chapters.write_text(json.dumps({"version": "chapter_markers.v1", "chapters": [
        {"id": "ch01", "title": "First step", "start": 0, "end": 1, "description": "Open the red screen"},
        {"id": "ch02", "title": "Second step", "start": 1, "end": 2, "description": "Check the blue screen"},
    ]}), encoding="utf-8")
    transcript = tmp_path / "transcript.json"
    transcript.write_text(json.dumps({"segments": [
        {"start": 0.2, "end": 0.8, "text": "Red screen"},
        {"start": 1.2, "end": 1.8, "text": "Blue screen"},
    ]}), encoding="utf-8")
    return video, chapters, transcript


def _cli(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def _rgb(image):
    result = subprocess.run(["ffmpeg", "-v", "error", "-i", str(image), "-frames:v", "1",
                             "-vf", "crop=2:2:80:60", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                            capture_output=True)
    assert result.returncode == 0
    return result.stdout[:3]


def test_build_real_chapter_screenshots_and_verify(tmp_path):
    video, chapters, transcript = _sources(tmp_path)
    bundle = tmp_path / "companion"
    result = _cli("build", video, chapters, transcript, "--title", "Two steps", "--output", bundle,
                  "--at", "ch01=0.3", "--at", "ch02=1.6")
    assert result.returncode == 0, result.stderr
    assert _cli("verify", bundle / "receipt.json").returncode == 0
    notes = (bundle / "companion.md").read_text(encoding="utf-8")
    assert "Red screen" in notes and "Blue screen" in notes
    assert "Open the red screen" in notes and "frames/01-ch01.png" in notes
    first, second = _rgb(bundle / "frames/01-ch01.png"), _rgb(bundle / "frames/02-ch02.png")
    assert first[0] > 150 and first[0] > first[2] * 2
    assert second[2] > 100 and second[2] > second[0] * 2


def test_rejects_bad_times_and_output_collision(tmp_path):
    video, chapters, transcript = _sources(tmp_path)
    bundle = tmp_path / "companion"
    assert _cli("build", video, chapters, transcript, "--title", "Two steps", "--output", bundle,
                "--at", "ch01=1.2").returncode == 2
    assert _cli("build", video, chapters, transcript, "--title", "Two steps", "--output", bundle).returncode == 0
    assert _cli("build", video, chapters, transcript, "--title", "Two steps", "--output", bundle).returncode == 2


def test_detects_source_output_and_receipt_drift(tmp_path):
    video, chapters, transcript = _sources(tmp_path)
    bundle = tmp_path / "companion"
    tutorial_companion.build(video, chapters, transcript, bundle, title="Two steps", at=[])
    receipt = bundle / "receipt.json"
    original = receipt.read_text(encoding="utf-8")
    payload = json.loads(original)
    payload["rows"][0]["title"] = "Invented"
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    assert _cli("verify", receipt).returncode == 2
    receipt.write_text(original, encoding="utf-8")
    (bundle / "companion.md").write_text("edited", encoding="utf-8")
    assert _cli("verify", receipt).returncode == 2
    (bundle / "companion.md").write_text(
        tutorial_companion._markdown(payload["title"], video, json.loads(original)["rows"]),
        encoding="utf-8",
    )
    assert _cli("verify", receipt).returncode == 0
    image = bundle / "frames/01-ch01.png"
    original_image = image.read_bytes()
    image.write_bytes(b"changed")
    assert _cli("verify", receipt).returncode == 2
    image.write_bytes(original_image)
    assert _cli("verify", receipt).returncode == 0
    transcript.write_text('{"segments":[]}', encoding="utf-8")
    assert _cli("verify", receipt).returncode == 2


def test_escapes_untrusted_text_and_marks_truncation(tmp_path):
    video, chapters, transcript = _sources(tmp_path)
    data = json.loads(chapters.read_text(encoding="utf-8"))
    data["chapters"][0]["title"] = "Step <one> [link]"
    chapters.write_text(json.dumps(data), encoding="utf-8")
    transcript.write_text(json.dumps({"segments": [
        {"start": 0.1 + i * 0.1, "end": 0.15 + i * 0.1, "text": "<script>hi</script>"}
        for i in range(7)
    ]}), encoding="utf-8")
    bundle = tmp_path / "companion"
    assert _cli("build", video, chapters, transcript, "--title", "<Tutorial>", "--output", bundle).returncode == 0
    notes = (bundle / "companion.md").read_text(encoding="utf-8")
    assert "&lt;Tutorial&gt;" in notes
    assert "&lt;script&gt;" in notes
    assert "1 further transcript segments omitted" in notes
