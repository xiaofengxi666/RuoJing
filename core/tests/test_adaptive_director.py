import asyncio
from urllib.request import urlopen

import pytest

from ruojing.adaptive_director import FILE, TAG, _add
from ruojing.playtesting import probe_page
from test_canvas import creator
from test_evolution import project_for


@pytest.fixture()
def director(creator):
    service = creator.app.state.services
    pid, base, revision = project_for(service)
    policy = dict(source="inspect", threshold=2, pace=1.1,
                  hints=dict(clarity="看闪光方向", execution="按住后松开", strategy="换条路"),
                  assist=dict(id="energy_reward", value=3))
    return creator, service.storage, pid, base + "/adaptive-director", dict(expected_revision=revision, policy=policy)


def test_add_does_not_reformat_the_entry():
    for text in ["<!doctype html><p>ok", "\ufeff<!doctype html>\r\n<head>ok", "<html><body>ok</body></html>",
                 "<head>  \r\n<script> const x = '<body>' </script>"]:
        assert _add(text).replace(TAG, "") == text


def test_director_polls_split_results_once_and_ignores_prior_result_after_retry(director):
    client, store, pid, api, body = director
    browser = client.app.state.services.engines["web"].browser()
    if not browser:
        pytest.skip("需要安装浏览器")
    store.write_game_file(pid, "index.html", """<!doctype html><head><script>
        window.view = { phase: "playing", result: "" };
        window.reads = 0;
        window.__ruojingInspect = () => { window.reads++; return view; };
        window.paces = [];
        addEventListener("ruojing:adapt", e => {
            paces.push(e.detail.pace);
            e.detail.accept("pace");
        });
        </script></head><body>Game</body>""")
    body["expected_revision"] = store.game_revision(pid)
    body["policy"].pop("assist")
    preview = client.post(api + "/preview", json=body)
    assert preview.status_code == 200, preview.text

    async def check():
        async with probe_page(browser, preview.json()["url"], local_only=True) as page:
            async def until(expression):
                async with asyncio.timeout(8):
                    while not await page.evaluate(expression):
                        await asyncio.sleep(.05)

            await until("!!document.getElementById('ruojing-local-director')")
            await page.evaluate("""window.guide = document.getElementById('ruojing-local-director').shadowRoot;
                guide.querySelector('button[aria-pressed]').click(); guide.getElementById('enable').click()""")

            async def advance(changes):
                await page.evaluate("reads = 0; Object.assign(view, " + changes + ")")
                await until("reads >= 2")
                return await page.evaluate("paces")

            assert await advance("{phase:'over',result:'lose'}") == []
            assert await advance("{phase:'playing'}") == []
            assert await advance("{phase:'over',result:'lose'}") == [1.1]
            assert "连续失败 2 次" in await page.evaluate("guide.querySelector('aside').textContent")
            assert await advance("{phase:'playing'}") == [1.1]
            assert await advance("{phase:'over',result:'win'}") == [1.1, 1]
            assert await page.evaluate("guide.querySelector('aside').hidden")
            assert not page.errors

    asyncio.run(check())


def test_preview_install_update_remove_and_history(director):
    client, store, pid, api, body = director
    initial = store.read_game_bytes_snapshot(pid, "index.html")[0]
    assert client.get(api).json()["installed"] is None
    preview = client.post(api + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    with urlopen(preview.json()["url"].replace("index.html", FILE)) as f:
        script = f.read()
    assert b"__RUOJING_DIRECTOR_CONFIG__" not in script
    assert FILE not in store.list_game_files(pid)
    result = client.put(api, json=body)
    assert result.status_code == 200, result.text
    assert client.get(api).json()["installed"] == body["policy"]
    assert client.put(api, json=body).status_code == 409
    assert store.read_game_bytes_snapshot(pid, FILE)[0] == script
    assert store.read_game_bytes_snapshot(pid, "index.html")[0].decode().count(TAG) == 1
    body["expected_revision"] = result.json()["revision"]
    body["policy"]["threshold"] = 3
    body["policy"].update(aid_causes=["clarity", "execution"], aid_delay=2,
                          signals={"resource": 1.25, "challenge": .8, "music": 1, "event": .5, "story": 1.5})
    updated = client.put(api, json=body)
    assert updated.status_code == 200 and updated.json()["installed"]["threshold"] == 3
    assert client.get(api).json()["installed"] == updated.json()["installed"] == body["policy"]
    assert client.post(api + "/remove", json={"expected_revision": updated.json()["revision"]}).status_code == 200
    assert FILE not in store.list_game_files(pid)
    assert store.read_game_bytes_snapshot(pid, "index.html")[0] == initial
    assert len([v for v in store.history.list(pid) if v["kind"] == "adaptive_director"]) == 3


def test_older_generated_module_can_be_updated_but_its_hand_edits_are_preserved(director, monkeypatch):
    from ruojing import adaptive_director as module
    from ruojing.storage import content_revision

    client, store, pid, api, body = director
    assert client.put(api, json=body).status_code == 200
    current = store.read_game_bytes_snapshot(pid, FILE)[0]
    header = current.split(b"\n", 1)[0]
    old_template = ("// previous release\nconst policy = " + module.PLACEHOLDER + ";\n").encode()
    monkeypatch.setattr(module, "LEGACY_TEMPLATES", {content_revision(old_template)})
    old = header + b"\n" + old_template.replace(module.PLACEHOLDER.encode(), header[len(module.PREFIX):])
    store.write_game_file(pid, FILE, old.decode() + "// local edit")
    assert client.get(api).status_code == 409
    assert client.post(api + "/remove", json={"expected_revision": store.game_revision(pid)}).status_code == 409
    assert store.read_game_bytes_snapshot(pid, FILE)[0].endswith(b"// local edit")
    store.write_game_file(pid, FILE, old.decode())
    assert client.get(api).json()["installed"] == body["policy"]
    body["expected_revision"] = store.game_revision(pid)
    assert client.put(api, json=body).status_code == 200
    assert store.read_game_bytes_snapshot(pid, FILE)[0] == current


def test_bounds_manual_edits_and_rollback(director, monkeypatch):
    client, store, pid, api, body = director
    for policy in [dict(assist=dict(id="energy_reward", value=20)), dict(assist=dict(id="unknown", value=2)),
                   dict(threshold=0), dict(pace=5), dict(script="invalid"), dict(aid_delay=-1), dict(aid_delay=6),
                   dict(aid_causes=[]), dict(aid_causes=["clarity", "clarity"]), dict(aid_causes=["typo"]),
                   dict(signals={"other": 1}), dict(signals={"music": .49}), dict(signals={"event": 1.51}),
                   dict(signals={"resource": True}), dict(signals={"story": "0.8"})]:
        assert client.put(api, json=body | dict(policy=body["policy"] | policy)).status_code in (400, 422)
    assert store.game_revision(pid) == body["expected_revision"]
    original = store.history.capture

    def fail(*args, **kwargs):
        if kwargs["kind"] == "adaptive_director":
            raise OSError("不能写入")
        return original(*args, **kwargs)

    monkeypatch.setattr(store.history, "capture", fail)
    assert client.put(api, json=body).status_code == 409
    assert store.game_revision(pid) == body["expected_revision"]
    assert FILE not in store.list_game_files(pid)
    store.write_game_file(pid, FILE, "我的脚本")
    body["expected_revision"] = store.game_revision(pid)
    assert client.put(api, json=body).status_code == 409
    assert client.post(api + "/remove", json={"expected_revision": body["expected_revision"]}).status_code == 409
    assert store.read_game_bytes_snapshot(pid, FILE)[0].decode() == "我的脚本"
