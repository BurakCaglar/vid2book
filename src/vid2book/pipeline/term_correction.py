"""The tail of stage 3: fix misrecognized technical terms in transcripts.

The model never rewrites text. It proposes replacements ("in segment 12, 'pie torch'
should be 'PyTorch'"), and only replacements that are small and that match the segment
are applied. Each applied fix is recorded in the transcript.
"""

from __future__ import annotations

from dataclasses import dataclass

from vid2book.llm import LlmClient
from vid2book.pipeline.common import combined_hint, video_info_block
from vid2book.pipeline.reporting import Reporter
from vid2book.prompts import data_block, load_prompt
from vid2book.schemas import Schema, Segment, TermCorrection, Transcript, TranscriptSource
from vid2book.schemas.video import VideoEntry
from vid2book.workspace import Project

LABEL = "term-correction"
# Characters of transcript text per model call.
_CHUNK_CHARS = 12000
# A fix may not grow the text by more than this many words or characters.
_MAX_EXTRA_WORDS = 2
_MAX_WRONG_CHARS = 60


class TermFix(Schema):
    segment: int
    wrong: str
    right: str


class TermFixes(Schema):
    fixes: list[TermFix]


@dataclass
class TermCorrectionSummary:
    corrected: int = 0  # transcripts processed in this run
    fixes: int = 0
    rejected: int = 0


def acceptable(fix: TermFix, texts: list[str]) -> bool:
    """Whether a proposed fix is a spelling correction rather than a rewrite."""
    if not 0 <= fix.segment < len(texts):
        return False
    wrong, right = fix.wrong, fix.right.strip()
    if not wrong.strip() or not right or wrong == right or "\n" in right:
        return False
    if len(wrong) > _MAX_WRONG_CHARS or wrong not in texts[fix.segment]:
        return False
    if len(right.split()) > len(wrong.split()) + _MAX_EXTRA_WORDS:
        return False
    return len(right) <= 2 * len(wrong) + 10


def _chunks(segments: list[Segment]) -> list[list[int]]:
    chunks: list[list[int]] = [[]]
    size = 0
    for index, segment in enumerate(segments):
        if size and size + len(segment.text) > _CHUNK_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(index)
        size += len(segment.text)
    return [chunk for chunk in chunks if chunk]


def correct_transcript(transcript: Transcript, llm: LlmClient, info: str) -> tuple[Transcript, int]:
    """Return the corrected transcript and the number of rejected proposals."""
    prompt = load_prompt("term_correction")
    segments = transcript.segments

    def ask(indices: list[int]) -> list[TermFix]:
        lines = "\n".join(f"[{index}] {segments[index].text}" for index in indices)
        rendered = prompt.render(video_info=info, transcript=data_block("transcript", lines))
        answer = llm.structured("cheap", rendered, TermFixes, label=LABEL, effort="low")
        return answer.value.fixes

    proposals = [fix for fixes in llm.map(ask, _chunks(segments)) for fix in fixes]
    texts = [segment.text for segment in segments]
    applied: list[TermCorrection] = []
    rejected = 0
    for fix in proposals:
        if not acceptable(fix, texts):
            rejected += 1
            continue
        texts[fix.segment] = texts[fix.segment].replace(fix.wrong, fix.right.strip())
        applied.append(
            TermCorrection(segment=fix.segment, wrong=fix.wrong, right=fix.right.strip())
        )
    corrected = transcript.model_copy(
        update={
            "segments": [
                segment.model_copy(update={"text": text})
                for segment, text in zip(segments, texts, strict=True)
            ],
            "term_corrected": True,
            "corrections": [*transcript.corrections, *applied],
        }
    )
    return corrected, rejected


def correct_terms(
    project: Project, llm: LlmClient, reporter: Reporter, *, force: bool = False
) -> TermCorrectionSummary:
    summary = TermCorrectionSummary()
    config = project.load_config()
    todo: list[tuple[VideoEntry, Transcript]] = []
    for entry in project.load_index().entries:
        transcript = project.load_transcript(entry.video_id)
        if transcript is None or transcript.source is TranscriptSource.NONE:
            continue
        if not transcript.segments or (transcript.term_corrected and not force):
            continue
        todo.append((entry, transcript))
    if not todo:
        return summary

    def work(item: tuple[VideoEntry, Transcript]) -> tuple[int, int]:
        entry, transcript = item
        info = video_info_block(
            project.load_meta(entry.video_id), combined_hint(config.context, entry.context)
        )
        corrected, rejected = correct_transcript(transcript, llm, info)
        project.save_transcript(corrected)
        return len(corrected.corrections) - len(transcript.corrections), rejected

    with reporter.progress("Correcting terms", len(todo)) as advance:
        results = llm.map(work, todo, on_done=lambda item: advance(item[0].title))
    summary.corrected = len(todo)
    summary.fixes = sum(fixes for fixes, _ in results)
    summary.rejected = sum(rejected for _, rejected in results)
    return summary
