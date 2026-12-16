"""Ablations used by both the simulated and genuine browser comparisons."""
from contextlib import ExitStack, contextmanager
from unittest.mock import patch


@contextmanager
def search_mode(mode):
    from ruojing import play_lab_search, turn_order

    if mode not in ("base", "adjacent", "current"):
        raise ValueError(mode)
    with ExitStack() as stack:
        if mode != "current":
            # Both stages keep metric selection, ending checks, budget and confirmation.
            # Disable the feasibility filter too, not just the extra candidates.
            if hasattr(play_lab_search, "turn_budget"):
                stack.enter_context(patch.object(play_lab_search, "turn_budget", return_value=None))
            elif mode == "adjacent":
                stack.enter_context(patch.object(turn_order, "_spare_turns", return_value=()))
        if mode == "base":
            stack.enter_context(patch.object(play_lab_search, "order_variants", return_value=()))
        yield
