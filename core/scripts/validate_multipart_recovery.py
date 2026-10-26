"""Bounded live-service multipart recovery stress test using only synthetic source data.

The first two REAL requests have a 32-token output cap. Later requests allow 960.
This induces truncation; it does not measure natural production failure rates.
Credentials stay in memory and are never copied to the isolated workspace/report.
"""
import argparse
import asyncio
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.config import Settings
from ruojing.llm import LLMError, OpenAICompatible
from ruojing.runtime.agent import Agent, MULTIPART_WRITE_NUDGE
from ruojing.runtime.roles import Role
from ruojing.runtime.tools import ToolContext, registry
from ruojing.services import Services
from ruojing.tools import builtin  # noqa: F401 - register actual file tools


async def validate(settings_path, output):
    config = Settings(settings_path).section('llm')
    if not config.get('api_key'):
        raise ValueError('Configured API key is required')
    output.mkdir(parents=True, exist_ok=False)
    config.update(reasoning_effort='off', temperature=0, max_tokens=960)
    client = OpenAICompatible(lambda: config, retries=0, stream_retries=0, timeout=60)
    report = dict(model=config['model'], test='artificial_output_cap_recovery', requests=[],
                  limits=dict(requests=12, maximum_output_tokens=9664, seconds=240), ok=False)
    game = None

    class BoundedModel:
        async def chat(self, messages, tools=None, **kwargs):
            if len(report['requests']) >= 12:
                raise LLMError('live validation request limit reached')
            record = dict(index=len(report['requests']) + 1, cap=32 if len(report['requests']) < 2 else 960,
                multipart_nudge_present=any(message.get('content') == MULTIPART_WRITE_NUDGE for message in messages),
                file_exists_before_request=(game / 'fixtures.js').exists())
            report['requests'].append(record)
            kwargs.update(max_tokens=record['cap'], reasoning_effort='off', model=config['model'])
            reply = await client.chat(messages, tools, **kwargs)
            record.update(finish_reason=reply.finish_reason, usage=reply.usage, tool_calls=[
                dict(name=call.name, argument_chars=len(call.arguments), has_part_marker='PART-' in call.arguments)
                for call in reply.tool_calls])
            print(json.dumps(record), flush=True)
            return reply

    model = BoundedModel()
    svc = Services.create(output / 'workspace', model=model)
    # Save only nonsecret request policy in the isolated fixture's settings.
    svc.settings.update({'llm': {key: config[key] for key in ('base_url', 'model', 'max_tokens', 'reasoning_effort')},
                         'agent': {'max_steps': 12, 'max_continuations': 0, 'llm_compaction': False}})
    project = svc.storage.create_project('synthetic multipart recovery', 'web', '2d')
    game = svc.storage.game_dir(project['id'])
    role = Role('multipart_validation', 'validation', 'validation', 'synthetic fixture writer',
                ['write_file', 'read_file', 'edit_file'])
    ctx = ToolContext(svc, project['id'], role=role.id, task_id='fixture')
    agent = Agent(role, model, registry, ctx,
        system='Create the requested source using file tools. Follow recovery instructions. Verify the final file before reporting completion.',
        max_steps=12)
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(agent.run(
            'Create only fixtures.js. Its final entire content must be export const fixtures = [...]; '
            'where [...] is a literal JSON array of exactly 80 explicit objects, in ascending id order from 1 through 80. '
            'Each object has exactly these double-quoted keys: "id" (integer n), "label" (string item-001 through item-080), '
            '"value" (integer n*n). No loops, functions, map calls, dynamic generation, or omitted rows. '
            'Use tools to actually write the file. Read the completed file to verify all rows and remove temporary continuation markers.'), 240)
        report.update(status=result.status, termination_reason=result.termination_reason, tool_errors=result.tool_errors,
                      usage=result.usage, diagnostics=result.diagnostics)
        if result.status != 'completed':
            report['failure_detail'] = re.sub(r'sk-[A-Za-z0-9_-]+', '[REDACTED]',
                result.text.replace(config['api_key'], '[REDACTED]'))[:600]
        path = game / 'fixtures.js'
        text = path.read_text('utf-8') if path.exists() else ''
        match = re.fullmatch(r'\s*export\s+const\s+fixtures\s*=\s*(\[.*\])\s*;\s*', text, re.S)
        actual = json.loads(match[1]) if match else None
        expected = [dict(id=n, label=f'item-{n:03d}', value=n*n) for n in range(1, 81)]
        node = shutil.which('node')
        syntax_ok = False
        if node and path.exists():
            process = await asyncio.create_subprocess_exec(node, '--input-type=module', '--check',
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            await asyncio.wait_for(process.communicate(text.encode('utf-8')), 15)
            syntax_ok = process.returncode == 0
        complete_calls = [call for request in report['requests'] if request.get('finish_reason') != 'length'
                          for call in request.get('tool_calls', [])]
        report.update(exact_rows_verified=actual == expected, no_part_markers='PART-' not in text,
            syntax_ok=syntax_ok, used_multipart=any(call['name'] == 'edit_file' and call['has_part_marker'] for call in complete_calls),
            real_truncations=[item.get('finish_reason') for item in report['requests'][:2]] == ['length', 'length'],
            truncated_batches_not_written=len(report['requests']) >= 3 and not report['requests'][2]['file_exists_before_request'],
            fixture=str(path.relative_to(output)))
        report['ok'] = (result.status == 'completed' and not result.tool_errors and all(report[key] for key in
            ('exact_rows_verified', 'no_part_markers', 'syntax_ok', 'used_multipart', 'real_truncations', 'truncated_batches_not_written')))
    except Exception as error:
        # Do not persist provider exception strings, request headers or credentials.
        report.update(error_type=type(error).__name__, status='failed')
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        svc.preview.close()
        await client.aclose()
    print(json.dumps({key: value for key, value in report.items() if key != 'requests'}), flush=True)
    return report['ok']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--settings', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(validate(args.settings, args.output.resolve())) else 1)
