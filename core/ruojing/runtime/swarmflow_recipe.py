"""Fixed SwarmFlow script. Never load a workflow from a game or a model."""
from swarmflow import agent, parallel, phase

META = {
    "name": "ruojing-play-exploration",
    "description": "同一局游戏，独立提出最小改动和反向对照。",
    "phases": ["并行提案"],
}

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["value"],
    "properties": {"value": {"type": "number"}},
}


async def run(args):
    phase("并行提案")
    return await parallel([
        lambda: agent("优先用最小的调整达到目标。\n" + args, label="minimal", schema=SCHEMA),
        lambda: agent("探索另一方向或更大幅度的变化，保留挑战。\n" + args, label="contrast", schema=SCHEMA),
    ])
