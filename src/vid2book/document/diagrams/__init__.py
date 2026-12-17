"""Diagram drawing: SVG for the site and PDF, Mermaid source for Markdown (D42).

``render_svg`` is pure and deterministic. Every internal id is prefixed with the
``element_id``. All text is escaped; labels are plain text.

CSS hooks (all elements also carry presentation attributes, so the SVG reads without a
stylesheet; CSS overrides them):

- ``dg-node``: ``<g data-node="id">`` per node (the player adds ``.is-focus``)
- ``dg-shape``: the node outline (rect, polygon or timeline dot)
- ``dg-label`` / ``dg-detail``: node text and its smaller second block
- ``dg-edge``: connector paths (flow, state, tree); ``dg-loop`` also marks self-loops
- ``dg-edge-label``: edge and message text; ``dg-edge-label-bg``: the chip behind it
  (``fill="Canvas"`` by default; override for themes)
- ``dg-lifeline``, ``dg-message`` (``dg-reply`` for dashed returns): sequence diagrams
- ``dg-axis``: the timeline axis
- ``dg-band``: ``<g data-group="id">`` per architecture layer; ``dg-group``: its rounded
  background rect (light tint); ``dg-group-label``: the layer name at the band's
  left/top edge. Boxes are ordinary ``dg-node`` groups and arrows ``dg-edge``.
"""

from __future__ import annotations

from vid2book.document.diagrams.mermaid import to_mermaid
from vid2book.document.diagrams.svg import render_svg

__all__ = ["render_svg", "to_mermaid"]
