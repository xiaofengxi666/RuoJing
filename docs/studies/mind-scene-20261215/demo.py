"""Create a labeled, separate local design example. No generation API or project writes."""
import asyncio
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-draft-20261215"))
from verify import CHECK, artifact, gallery, replay

OUT = ROOT / ".validation/gm21"
ROOM = OUT / "room"


def once(body, before, after):
    assert body.count(before) == 1
    return body.replace(before, after)


def prepare():
    source = artifact("new")
    assert replay.source_revision(source) == "91bb86004d96b3ec512d8e88d560b90b8b8ae74253c410691c8eaaee1b0f25d8"
    html = (source / "index.html").read_text("utf8")
    html = once(html, "云邮局 · CLOUD POST", "云邮局 · 场景实验样例")
    html = once(html, '<section><div id="info"></div>', '<div class="place" id="here"></div>'
                '<div class="place" id="onward"></div><section><div id="info" aria-live="polite"></div>')
    html = once(html, '全部投递', '<span id="send">全部投递</span>')
    css = (source / "style.css").read_text("utf8") + "\n" + (HERE / "scene.css").read_text("utf8")
    art = (source / "src/art.js").read_text("utf8")
    art = once(art, "if(W>345)", "if(W>345&&mode!=='game')")
    art = once(art, "let play=mode==='game'", "if(mode==='game'){drawRoute(ms,t,state,tuning);return}\nlet play=mode==='game'")
    art += "\n" + (HERE / "scene.js").read_text("utf8")
    main = (source / "src/main.js").read_text("utf8")
    main = once(main, "({station:0,total:", "({deliveries:[],station:0,total:")
    main = once(main, "state.choice=n;", "state.deliveries.push(n===1?count:0);state.choice=n;")
    main = once(main, "$('record').textContent=`五站航程完成 · 共 ${total} / 13 封`;",
                """$('record').innerHTML=state.deliveries.map((n,k)=>`<span>第${k+1}站<strong class="${n?'':'skip'}">${n?'+'+n:'跳过'}</strong></span>`).join('');""")
    main = once(main, "$('num').textContent=station+1;", """
 $('here').innerHTML=(station===mail.length-1?'末站':'本站')+'<strong>'+mail[station]+'</strong> 封';
 $('onward').hidden=station>=mail.length-1;
 $('onward').innerHTML=$('onward').hidden?'':'下站 <strong>'+mail[station+1]+'</strong> 封';
 $('send').textContent='投递 '+mail[station]+' 封';
 $('num').textContent=station+1;""")
    files = {"index.html":html,"style.css":css,"src/main.js":main,"src/art.js":art}
    key = gallery.digest("".join(files.values()).encode())[:12]
    game = OUT / "versions" / key / "game"
    if not game.exists():
        shutil.copytree(source, game)
        for path, text in files.items():
            (game / path).write_text(text, encoding="utf8", newline="\n")
    assert all((game / path).read_text("utf8") == text for path,text in files.items())
    assert replay.source_revision(source) == replay.read(CHECK / "new/manifest.json")["revision"]
    return game


async def main():
    game = prepare()
    revision = replay.source_revision(game)
    print("scene", game.parent.name, revision, flush=True)
    dest, sha = await gallery.build_game(game, OUT / "cache", OUT / "bundle", revision)
    assert gallery.place(ROOM,"scene.html",(OUT / "cache" / dest).read_bytes()) == sha
    gallery.place(ROOM,"original.html",(CHECK.parent / "room/games/new.html").read_bytes())
    if "--bundle" in sys.argv:
        return
    for w in (390,320,1440):
        for route in ([0] if "--quick" in sys.argv else [0,1]):
            item = await replay.one(replay.DEFAULT_BROWSER, game, game.parent/"proof","cloud",route,w)
            attempt = item["attempts"][item["measured"]]
            assert item["passed"] and not any(attempt[k] for k in ("overflow","small","clipped")), attempt["checks"]
    print("OK",sha[:12],flush=True)


if __name__ == "__main__":
    asyncio.run(main())
