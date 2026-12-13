from . import playtest  # noqa: F401 — register the playtesting tools after builtin tools
from . import player_strategies
from . import decision_probe
from . import knowledge  # noqa: F401 — search_knowledge / read_knowledge
from . import peer_review  # noqa: F401 — independently attributed source review reports
from . import character_workflow  # noqa: F401 — stage artifacts; human acceptance is separate
from . import character_avatar  # noqa: F401 — real Blender source inspection and VRM export
from . import web_bundle  # noqa: F401 — deterministic single-file web delivery
from . import subagents  # noqa: F401 — bounded read-only delegation
from . import host_access  # noqa: F401 — run-scoped full-access host file and shell tools
from . import dsl  # noqa: F401 — dsl_check / dsl_outline for .rj projects
from . import sprite_prep  # noqa: F401 — deterministic background removal for generated sprites
from . import discovery  # noqa: F401
from . import game_assets  # noqa: F401
from . import execution_plan  # noqa: F401
from . import canvas  # noqa: F401 — read_canvas
