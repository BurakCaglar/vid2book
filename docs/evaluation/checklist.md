# Manual review checklist

Go through this after a run of the real evaluation set (`uv run pytest -m eval`, see
`tests/test_evaluation.py`), on two or three sections picked at random and on every
section the quality report lists as `failed`. Record what you find next to the run's
file in `docs/evaluation/results/`.

## Against the video

- [ ] Open three timestamp links per section: the video says there what the sentence
      says.
- [ ] No sentence presents as the video's content something the video does not say.
- [ ] Code matches the screen or the repository; partial code is marked as partial.
- [ ] Corrections (`correction` blocks) are right, and dated where the matter depends
      on a version.

## As a reader

- [ ] The section teaches on its own: each concept says what it is, why it exists,
      gives an example, a realistic use and the common mistakes, as far as the video
      covers them.
- [ ] No filler, no "in this video", no announcing or summarizing of the section.
- [ ] Supplement boxes answer a real gap and are marked as added by the AI.
- [ ] Every objective is tested by a question, and the answers explain why.
- [ ] Diagrams and tables explain something the text does not explain as well.
- [ ] Terms are written as the glossary writes them.

## The output

- [ ] The site works offline (open `index.html` from disk), on a phone width, in dark
      mode, with the keyboard.
- [ ] A section that failed validation shows its warning, in the site and in Markdown.
- [ ] The Markdown export reads well on its own.

## The report

- [ ] `reports/quality.json`: the numbers match what you saw (coverage, unlinked
      paragraphs, focus, code, objectives, corrections).
- [ ] Compare with the previous run of the same set: what got worse, and why?
