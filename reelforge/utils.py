from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, List, Sequence


def ensure_dir(path: str | Path) -> Path:
    directory = Path(path)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def clean_filename(value: str, fallback: str = "clip") -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = value.strip("-")
    return value[:70] or fallback


def write_json(path: str | Path, data: object) -> None:
    with Path(path).open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
        file.write("\n")


def read_json(path: str | Path) -> object:
    with Path(path).open("r", encoding="utf-8") as file:
        return json.load(file)


def require_executable(name: str, install_hint: str) -> str:
    executable = shutil.which(name)
    if not executable:
        raise RuntimeError(f"{name} was not found. {install_hint}")
    return executable


def run_command(command: Sequence[str], *, capture_output: bool = False) -> subprocess.CompletedProcess:
    print("\n$ " + " ".join(str(part) for part in command))
    result = subprocess.run(
        list(command),
        check=False,
        text=True,
        capture_output=capture_output,
    )
    if result.returncode != 0:
        stderr = result.stderr or ""
        stdout = result.stdout or ""
        raise RuntimeError(
            "Command failed with exit code "
            f"{result.returncode}: {' '.join(command)}\n{stdout}\n{stderr}"
        )
    return result


def seconds_to_timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def seconds_to_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def wrap_caption_text(text: str, max_chars: int = 32) -> str:
    words = text.strip().split()
    if not words:
        return ""

    lines: List[str] = []
    current: List[str] = []
    current_len = 0

    for word in words:
        additional = len(word) + (1 if current else 0)
        if current and current_len + additional > max_chars:
            lines.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += additional

    if current:
        lines.append(" ".join(current))
    return r"\N".join(lines[:3])
