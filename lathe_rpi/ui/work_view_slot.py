"""Adds the live work view to a screen layout - or nothing at all when disabled."""

from __future__ import annotations

import config as cfg


def add_work_view(layout, mode):
    """Return the WorkView added to `layout`, or None when cfg.ANIMATION_ENABLED is False.

    When disabled, ui.work_view is never imported and no widget, timer or model
    exists; the layout gets the plain stretch it had before the view existed.
    """
    if not cfg.ANIMATION_ENABLED:
        layout.addStretch()
        return None
    from ui.work_view import WorkView
    view = WorkView(mode)
    layout.addWidget(view, 1)
    return view
