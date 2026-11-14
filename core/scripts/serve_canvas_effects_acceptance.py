"""Isolated browser fixture. Real app, storage, uploads and renderers; scripted AI response, no paid calls."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402
from ruojing.app import app  # noqa: E402
from ruojing.effect_composition import EffectComposition  # noqa: E402
from ruojing.llm import ChatResult  # noqa: E402

calls = []


class EffectFixture:
    async def chat(self, messages, tools=None, *, model=None, **kwargs):
        prompt = messages[-1]['content']
        if '游戏特效设计师' not in prompt:
            raise AssertionError('Unexpected model call in isolated effect acceptance')
        calls.append({'model': model, 'prompt': prompt, 'tools': tools or []})
        Path(os.environ['RUOJING_EFFECT_FIXTURE_LOG']).write_text(json.dumps(calls, ensure_ascii=False), encoding='utf-8')
        await asyncio.sleep(.8)
        if 'FAIL_EFFECT_FIXTURE' in prompt:
            value = {'composition': {'effect_id': 'holy/heal'}}
        else:
            composition = EffectComposition.model_validate(dict(name='AI 蓝焰星环', duration=2,
                layers=[dict(id='charge', name='蓝焰蓄力', type='glow', duration=.6, size=5, end_size=28,
                             color='#4499ff', end_color='#99eeff', opacity=.65),
                        dict(id='ring', name='扩散星环', type='ring', start=.35, duration=.9,
                             color='#66ccff', end_color='#cc88ff', size=12, end_size=88),
                        dict(id='sparks', name='金色火花', type='particles', start=.4, duration=1.4,
                             count=48, size=4, end_size=0, speed=62, color='#ffe099', end_color='#ff9955')]))
            value = {'summary': '先聚拢蓝焰，再展开星环，最后金色火花消散。', 'composition': composition.model_dump()}
        return ChatResult(content=json.dumps(value, ensure_ascii=False), tool_calls=[], usage={'prompt_tokens': 50, 'completion_tokens': 80})


original_lifespan = app.router.lifespan_context


@asynccontextmanager
async def lifespan(application):
    async with original_lifespan(application):
        application.state.services.model = EffectFixture()
        yield


app.router.lifespan_context = lifespan

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning')
