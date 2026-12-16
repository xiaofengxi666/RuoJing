"""Motion evidence is restricted to the recorded sprite and one coherent paint."""
import asyncio

import pytest
from PIL import Image

from ruojing.game_capture import confirm_layered_assets
from ruojing.playtesting import PlayScenario, run_scenario


def test_pixels_must_match_the_same_observed_translation(tmp_path):
    points = [[3 + (i % 5) * 16, 6 + (i // 5) * 20, *([238, 191, 30] if i % 2 else [25, 100, 170])]
              for i in range(20)]
    path = tmp_path / "frame.png"

    def identify(offsets, count=20, shift=4, rest=0):
        image = Image.new("RGB", (128, 96), "#454545")
        for i, (x, y, *color) in enumerate(points):
            if i < count or rest:
                image.putpixel((x + (shift if i < count else rest), y), tuple(color))
        image.save(path)
        runtime = dict(assets=[], pending=[dict(path="a.svg", points=points)], paint_transforms=offsets)
        confirm_layered_assets(path, runtime)
        assert "pending" not in runtime and "paint_transforms" not in runtime
        return runtime

    move = [1, 0, 0, 1, 4, 0]
    one = [[move]]
    assert identify(one, 14)["asset_pixels"]["a.svg"] == dict(matched=14, sampled=20, paint_transform=move)
    assert not identify(one, 13)["assets"]
    assert not identify([[move, [1, 0, 0, 1, 7, 0]]], 10, rest=7)["assets"]
    assert not identify([[], [move]])["assets"]
    assert not identify([[[1, 0, 0, 1, 35, 0]]], shift=35)["assets"]
    assert not identify([[[1, 0, 0, 1, 4, False], [4.0, 0], None, 3, []]])["assets"]
    assert not identify(None)["assets"]


def test_layered_moving_art_remains_hidden_behind_opaque_canvas(services, tmp_path):
    service = services(lambda *_: pytest.fail("no model required"))
    project = service.storage.create_project("移动图案", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "banner.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="180" height="160">'
        '<rect width="180" height="160" fill="#163e5c"/>'
        '<path fill="#fac132" d="M0 0h180L0 160z"/>'
        '<circle cx="90" cy="75" r="28" fill="#c23449"/></svg>', "utf8")
    (game / "index.html").write_text("""<!doctype html>
    <style>canvas{position:absolute;top:0;left:0;width:300px;height:260px}</style>
    <canvas id="scene" width="300" height="260"></canvas>
    <canvas id="veil" width="300" height="260"></canvas>
    <script>
    window.__ruojingReady=false;
    const ctx = scene.getContext("2d"), mask = veil.getContext("2d"), img = new Image();
    let turn = 0;
    function draw(t) {
      ctx.clearRect(0,0,300,260);
      ctx.drawImage(img, 40+8*Math.sin(t/180), 50);
      window.__ruojingReady=true;
      requestAnimationFrame(draw);
    }
    veil.onclick = () => {
      if (++turn === 1) mask.fillRect(0,0,300,260);
      else mask.clearRect(0,0,300,260);
    };
    img.onload = () => requestAnimationFrame(draw);
    img.src = "banner.svg";
    window.__ruojingInspect=()=>({turn});
    </script>""", "utf8")
    scenario = PlayScenario(name="可见性", steps=[dict(action="click", x=100, y=120, label=str(turn),
        capture=True, expect=dict(area="progress", path="turn", value=turn)) for turn in (1, 2)])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "moves", scenario, production=True,
                                      mind_loop="delivery", require_performance=False, require_audio=False))
    assert result["ok"], result["errors"]
    shots = [shot["runtime"] for shot in result["screenshots"]]
    assert [r["assets"] for r in shots] == [["banner.svg"], [], ["banner.svg"]]
    assert all("paint_transforms" not in r and "pending" not in r and "tracking_paints" not in r for r in shots)
