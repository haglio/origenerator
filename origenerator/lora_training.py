from __future__ import annotations

import json
import subprocess
import time
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path

from app_support.file_stamp import stamp_of
from app_support.win32 import process_started

from origenerator import timing
from origenerator.gallery import JobKind
from origenerator.run_toast import RunOutcome
from origenerator.training_rounds import IMAGE_SUFFIXES, IN_THE_BACKGROUND, NO_WINDOW

TRAINERS = Path(__file__).resolve().parents[1] / "tools"


class TrainingState(Enum):
    UNTRAINED = "untrained"
    CURRENT = "current"
    OUT_OF_DATE = "out of date"


def training_state(trained: Path, image_stamps: dict) -> TrainingState:
    try:
        kept = json.loads(trained.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return TrainingState.UNTRAINED
    if kept.get("photo_stamps") == image_stamps:
        return TrainingState.CURRENT
    return TrainingState.OUT_OF_DATE


@dataclass(frozen=True)
class TrainingOffer:
    label: str
    enabled: bool
    tooltip: str
    images: int
    folder: Path
    trash_tooltip: str | None = None


def train_tooltip(name: str, folders: list[Path], each: str = "") -> str:
    return (f"Trains the next version of {name} from the images in "
            f"{' and '.join(str(folder) for folder in folders)}{each}. Your own generations "
            "come first: the training pauses whenever ComfyUI has work and picks up where it "
            "stopped.")


@dataclass(frozen=True)
class Refusal:
    message: str
    is_an_error: bool

    def tell(self) -> None:
        from origenerator import alert  # noqa: PLC0415

        if self.is_an_error:
            alert.error("Train", self.message, a_session_can_work_on=True)
        else:
            alert.warning("Train", self.message)


def why_it_cannot_train(program: tuple, program_settings: tuple[str, str], subject: str,
                        folder: Path, has_images: bool) -> Refusal | None:
    if None in program:
        return Refusal("No training program is set up: content.local.json names no "
                       f"{program_settings[0]} and {program_settings[1]}.", is_an_error=True)
    folder.mkdir(parents=True, exist_ok=True)
    if not has_images:
        return Refusal(f"Put images of {subject} in {folder}, then press Train again.", is_an_error=False)
    return None


def offer(state: TrainingState, **shown) -> TrainingOffer:
    return TrainingOffer("Train" if state is TrainingState.UNTRAINED else "Retrain",
                         state is not TrainingState.CURRENT, **shown)


def image_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES)


def image_stamps(images: list[Path]) -> dict[str, list[int] | None]:
    stamps = {}
    for image in images:
        stamps[f"{image.parent.name}/{image.name}"] = stamp_of(image)
    return stamps


def work_files(work: Path) -> dict[str, str]:
    return {
        "work": str(work),
        "status": str(work / "status.json"),
        "log": str(work / "training.log"),
        "job_file": str(work / "job.json"),
        "process": str(work / "process.json"),
        "trained": str(work / "trained.json"),
    }


@dataclass(frozen=True)
class Trainer:
    pid: int
    started: int | None
    began: float

    def running(self) -> bool:
        return self.started is not None and process_started(self.pid) == self.started

    def stop(self) -> None:
        if self.running():
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.pid)],
                           capture_output=True, creationflags=NO_WINDOW, check=False)


def start(job: dict, python: Path, trainer: Path, **for_the_program) -> Trainer:
    Path(job["work"]).mkdir(parents=True, exist_ok=True)
    Path(job["status"]).unlink(missing_ok=True)
    Path(job["log"]).unlink(missing_ok=True)
    Path(job["job_file"]).write_text(json.dumps(dict(job, **for_the_program)), encoding="utf-8")
    with open(job["log"], "ab") as log:
        process = subprocess.Popen([str(python), str(trainer), "run", job["job_file"]],
                                   stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=IN_THE_BACKGROUND)
    started = Trainer(process.pid, process_started(process.pid), time.time())
    Path(job["process"]).write_text(json.dumps(asdict(started)), encoding="utf-8")
    return started


def trainer_of(job: dict) -> Trainer | None:
    try:
        return Trainer(**json.loads(Path(job["process"]).read_text(encoding="utf-8")))
    except (KeyError, OSError, ValueError, TypeError):
        return None


def _durations(folder: Path) -> list[float]:
    try:
        return json.loads((folder / "durations.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def time_taken(job: dict, trainer: Trainer) -> float:
    try:
        ended = Path(job["status"]).stat().st_mtime
    except OSError:
        ended = time.time()
    return ended - trainer.began


def note_duration(folder: Path, seconds: float) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "durations.json").write_text(json.dumps(([*_durations(folder), seconds])[-10:]),
                                           encoding="utf-8")


def typical_seconds(folder: Path) -> float | None:
    return timing.estimate_seconds(_durations(folder))


def trainings(folder: Path) -> list[dict]:
    jobs = []
    for job_file in sorted(folder.glob("*/job.json")):
        try:
            jobs.append(json.loads(job_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return jobs


def running_trainings(folder: Path) -> list[dict]:
    return [job for job in trainings(folder)
            if (trainer := trainer_of(job)) is not None and trainer.running()]


def outcome_of(job: dict, *, ok: bool, seconds: float | None) -> RunOutcome:
    return RunOutcome(kind=JobKind.TRAINING, display_name=job["display_name"],
                      seconds=seconds, ok=ok, source="", generation="")


def untaken_lora(job: dict) -> str | None:
    status = read_status(job) or {}
    if status.get("state") != "done" or status.get("taken"):
        return None
    return status["lora"]


def mark_taken(job: dict) -> None:
    _mark(job, taken=True)


def _mark(job: dict, **marks) -> None:
    Path(job["status"]).write_text(json.dumps(dict(read_status(job) or {}, **marks)),
                                   encoding="utf-8")


def read_status(job: dict) -> dict | None:
    try:
        return json.loads(Path(job["status"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def take_up(kind, *, adopt, take) -> None:
    for job in kind.trainings():
        trainer = trainer_of(job)
        if trainer is None:
            continue
        if trainer.running():
            adopt(job, trainer)
        elif (lora := untaken_lora(job)) is not None:
            take(job, lora)
