"""The stage registry: names, order and the delivery phase each stage arrives in."""

from __future__ import annotations

from dataclasses import dataclass

from vid2book.errors import ConfigError, StageNotAvailableError


@dataclass(frozen=True)
class StageInfo:
    number: int
    name: str
    title: str
    phase: int  # delivery phase (PROJECT_SPEC.md section 15)


STAGES: tuple[StageInfo, ...] = (
    StageInfo(0, "resolve", "Resolve inputs into videos", 1),
    StageInfo(1, "acquire", "Acquire subtitles and media", 1),
    StageInfo(2, "preanalyze", "Classify video type", 7),
    StageInfo(3, "transcript", "Build transcripts", 1),
    StageInfo(4, "frames", "Select frames", 7),
    StageInfo(5, "frame-understanding", "Read frames", 7),
    StageInfo(6, "code", "Reconstruct code", 7),
    StageInfo(7, "units", "Extract knowledge units", 2),
    StageInfo(8, "outline", "Synthesize the outline", 2),
    StageInfo(9, "gaps", "Analyze gaps", 8),
    StageInfo(10, "write", "Write sections", 2),
    StageInfo(11, "localize", "Localize", 9),
    StageInfo(12, "validate", "Validate", 8),
    StageInfo(13, "export", "Export", 2),
)

# Phases delivered so far. Phase 7 (visual) is optional and not built yet.
DONE_PHASES = frozenset({1, 2, 3, 4, 5, 6, 8})


def implemented(stage: StageInfo) -> bool:
    return stage.phase in DONE_PHASES


def implemented_stages() -> list[StageInfo]:
    return [stage for stage in STAGES if implemented(stage)]


def pending_stages() -> list[StageInfo]:
    return [stage for stage in STAGES if not implemented(stage)]


def get_stage(name: str) -> StageInfo:
    """Look up a stage by name or number; reject stages of later phases clearly."""
    for stage in STAGES:
        if name in (stage.name, str(stage.number)):
            if not implemented(stage):
                raise StageNotAvailableError(
                    f"Stage '{stage.name}' is not implemented yet "
                    f"(planned for phase {stage.phase}).",
                    hint="Available now: " + ", ".join(s.name for s in implemented_stages()) + ".",
                )
            return stage
    raise ConfigError(
        f"Unknown stage '{name}'.", hint="Stages: " + ", ".join(s.name for s in STAGES) + "."
    )
