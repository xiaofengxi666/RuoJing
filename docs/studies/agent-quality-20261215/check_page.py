"""Open the static research page locally and compare the UI with the Python search."""
import argparse
import asyncio
import base64
from collections import Counter
from hashlib import sha256
import json
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import ORIGINAL, candidates, deliver
from probe import DEFAULT_BROWSER, probe_page


async def check(width, height, out, root, preview):
    data_dir = root / "verified-v2"
    source = (preview or data_dir / "full-search.json").read_bytes()
    if not preview:
        notes = (data_dir / "notes-cloud.json").read_bytes()
        suite = (data_dir / "scorecard.json").read_bytes()
        rotation = (data_dir / "rotation.json").read_bytes()
    data = json.loads(source)
    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height,
                        deviceScaleFactor=1, mobile=width < 600))
    async with probe_page(str(DEFAULT_BROWSER), (root / "index.html").as_uri(), local_only=True, prepare=prepare) as page:
        for _ in range(100):
            if await page.evaluate("""document.readyState==='complete' && window.playStudy &&
                document.querySelector('img')?.naturalWidth===6240 &&
                [...document.querySelectorAll('.demos img,dialog img')].every(i=>i.naturalWidth===3900)"""):
                break
            await asyncio.sleep(.05)
        else:
            raise RuntimeError("Images or search data not loaded")
        assert await page.evaluate("window.playStudy.sha256") == sha256(source).hexdigest()
        if not preview:
            assert await page.evaluate("window.playStudy.notes") == sha256(notes).hexdigest()
            assert await page.evaluate("window.playStudy.suite") == sha256(suite).hexdigest()
            assert await page.evaluate("window.playStudy.touch.sha256") == sha256(rotation).hexdigest()
            assert await page.evaluate("window.playStudy.source") == json.loads(suite)["source"]
        assert not page.errors, page.errors
        await asyncio.sleep(.25)
        async def shot(name):
            result = await page.send("Page.captureScreenshot", {"format": "png"})
            (out / f"{name}-{width}.png").write_bytes(base64.b64decode(result["data"]))
        await shot("page")
        assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        delivery = json.loads((root / "delivery-20261216.json").read_bytes())
        assert sha256((root / "endings.webp").read_bytes()).hexdigest() == delivery["webp"]
        totals = await page.evaluate("""[...document.querySelectorAll('#delivery tbody tr')].map(r=>
            [...r.cells].slice(1).map(c=>c.textContent))""")
        def rating(group):
            return "缺图" if None in group.values() else str(sum(group.values()))
        assert totals == [[rating(r["visual"][d]) for d in ("mobile", "desktop")] + [str(r["pages"])]
                          for r in delivery["runs"]]
        assert await page.evaluate("""(() => {
          const img = document.querySelector('#delivery img')
          if(img.naturalWidth!==4320 || img.naturalHeight!==900 || endings.length!==3)return false
          for(const i of [0,2,1]){
            endings[i].click()
            const photo = img.getBoundingClientRect(), box = img.parentElement.getBoundingClientRect()
            if(Math.abs(photo.left+i*box.width-box.left)>1 || endings[i].offsetHeight<44 ||
               !endings.every((b,j)=>b.getAttribute('aria-pressed')===String(i===j)) ||
               !document.querySelector('#delivery figcaption').textContent.includes(
                 ['第undefined更','第四更','观测1次'][i]))return false
          }
          img.closest('figure').scrollIntoView({block:'center'})
          return document.documentElement.scrollWidth<=innerWidth
        })()""")
        await shot("delivery")
        assert await page.evaluate("""(() => {
          for (const [i,b] of games.entries()) {
            b.click()
            if ($('timing').hidden !== !!i || b.getAttribute('aria-pressed')!=='true' ||
               !$('opening').href.endsWith('frames.html#'+['tram1','cloud2','snow1','pond1'][i]))return false
          }
          games[0].click()
          for (const [i,b] of times.entries()){
            b.click()
            if(b.getAttribute('aria-pressed')!=='true'||!$('stamp').textContent)return false
          }
          times[1].click()
          document.querySelector('figure').scrollIntoView()
          return true
        })()""")
        await shot("early")
        if not preview:
            measured = json.loads(rotation)
            assert await page.evaluate("""(() => {
                $('touch').querySelector('summary').click()
                $('touch').scrollIntoView()
                return $('touch').open && !$('touch').hidden && document.documentElement.scrollWidth<=innerWidth
            })()""")
            values = await page.evaluate("""[...document.querySelectorAll('#touch table tr')].slice(1)
                .map(row=>[...row.querySelectorAll('td')].map(cell=>cell.textContent))""")
            expected = []
            for view in ("390-fixed", "390-turn", "320-fixed", "320-turn", None):
                result = []
                for side in ("mind", "codex"):
                    sums = Counter()
                    for tag, row in measured["records"].items():
                        if f"-{side}-" in tag and (not view or tag.endswith(view)):
                            sums.update({k: row[k] for k in ("size44", "targets", "rounds", "hit9")})
                    assert sums["rounds"] == (8 if view else 32) and sums["targets"] == sums["hit9"]
                    result.append(f"{sums['size44']} / {sums['targets']}")
                expected.append(result)
            assert values == expected and values[-1] == ["168 / 168", "137 / 168"]
            flags = [(tag, f) for tag, row in measured["records"].items() for f in row["flags"] if not f["size44"]]
            assert all("-codex-" in tag for tag, _ in flags)
            by_key = Counter(f["button"] for _, f in flags)
            assert by_key.total() == 31 and sum(by_key[k] for k in ("k1", "k2", "k3")) == 23
            assert (by_key["replay"], by_key["start"], by_key["undo"]) == (4, 2, 2)
            small = [tag for tag, f in flags if f["button"] == "replay" and f["shown"][1] == 35.1]
            assert sorted(small) == ["cloud2-codex-320-turn", "cloud2-codex-390-turn"]
            text = await page.evaluate("$('targetMisses').textContent")
            for label, count in [("选项键", 23), ("再玩", 4), ("开始", 2), ("撤销", 2)]:
                assert f"{label}占 {count} 次" in text
            await shot("targets")
            await page.evaluate("$('touch').open=false;true")
        rows = await page.evaluate("""(() => {
          const result={}
          for (const p of paths.keys()){
            $('path').value=p
            $('path').dispatchEvent(new Event('change'))
            result[p]=$('try').hidden?null:$('result').querySelector('b').innerText
          }
          $('reset').click()
          $('try').click()
          const next=$('path').value
          $('reset').click()
          $('rules').scrollIntoView()
          return [result,next,$('path').value]
        })()""")
        assert rows[1:] == ["21121", "12121"]
        legal = ["".join(k) for k in product("12",repeat=5) if deliver(k, ORIGINAL) is not None]
        assert list(sorted(rows[0])) == sorted(legal)
        for p, alt in rows[0].items():
            _, options = candidates(p, legal)
            best = max(options, key=lambda path: deliver(path, ORIGINAL), default=p)
            assert alt == (best if deliver(best, ORIGINAL) > deliver(p, ORIGINAL) else None)
        assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not page.errors and not page.blocked
        await shot("search")
        for i, device in enumerate(["desktop", "mobile"]):
            await page.evaluate(f"deviceButtons[{i}].click();true")
            selected = await page.evaluate("""(() => {
              const rows={}, advice={}
              for (const p of paths.keys()){
                $('actual').value=p
                $('actual').dispatchEvent(new Event('change'))
                if ($('path').value!==p || document.documentElement.scrollWidth>innerWidth) return false
                if(!!$('optimal')!==(p==='21211') ||
                  (p==='21211'&&!$('optimal').textContent.includes('10 封')))return false
                advice[p]=$('advice').hidden?null:{
                  copy:$('advice').querySelector('p').textContent,
                  swing:[...document.querySelectorAll('.stepscore')].slice(1).map(row=>
                    [...row.children].slice(1).map(v=>Number(v.textContent)))
                }
                rows[p]=[...document.querySelectorAll('#observed .trace')].map(row=>({
                  caption:row.querySelector('.row span').textContent,
                  keys:[...row.querySelectorAll('code')].map(node=>node.textContent),
                  values:[...row.querySelectorAll('.trial b')].map(node=>node.textContent),
                  checks:row.querySelectorAll('.trial.replay').length
                }))
              }
              const shortcuts=[]
              for(const button of document.querySelectorAll('#starts button')){
                button.click()
                shortcuts.push($('path').value)
              }
              $('reset').click()
              $('pilot').scrollIntoView()
              return [rows,advice,shortcuts,$('actual').value,[...$('summary').querySelectorAll('b')].map(b=>b.textContent)]
            })()""")
            rows, advice, shortcuts, reset, stats = selected
            assert shortcuts == ["12121", "12122", "22122", "22221", "22222"] and reset == "12121"
            if not preview:
                previous = json.loads((data_dir / "search-budget.json").read_bytes())
                def optimal_starts(record):
                    return {k for k, v in record["starts"].items() if v[device]["search"]["optimum"]}
                assert optimal_starts(data) - optimal_starts(previous) == {"12122", "22122"}
                assert not optimal_starts(previous) - optimal_starts(data)
            assert rows["21211"] == [] and set(rows) == set(legal)
            assert stats == [f"{data['totals'][device][key]['improved']} / 18" for key in ("control", "search")]
            assert advice["21211"] is None
            for start, info in data["starts"].items():
                if not preview:
                    expected = json.loads(notes)["cases"][start][device]["search"]
                    swing = expected.get("changes")
                    assert advice[start] == dict(copy=expected["suggestion"],
                                                 swing=[swing["start"], swing["candidate"]] if swing else [])
                for arm, block in zip(("control", "search"), rows[start], strict=True):
                    entry = info[device][arm]
                    assert block["keys"] == [v["input"] for v in entry["trials"]]
                    issue = {"unfinished": "局中", "unavailable": "不可用", "other": "不可比"}
                    assert block["values"] == [issue[v["problem"]] if "problem" in v else f"{v['score']} 封"
                                                for v in entry["trials"]]
                    assert block["checks"] == int(entry["improved"])
                    if entry["improved"]:
                        assert block["caption"] == f"复跑确认 {entry['best']} 封"
            await shot(device)
        if not preview:
            across = await page.evaluate("$('across').textContent")
            assert all(part in across for part in ("144 组", "76 组", "138 组", "70 页", "62 页", "8 页"))
            for name, item in json.loads(suite)["builds"].items():
                assert sha256((data_dir / (item["source"] + ".json")).read_bytes()).hexdigest() == item["sha256"]
                assert sha256((data_dir / f"notes-{name}.json").read_bytes()).hexdigest() == item["notes_sha256"]
                board = await page.evaluate("""(() => {
                  const code=""" + json.dumps(name) + """
                  builds.find(b=>b.dataset.id===code).click()
                  if($('more').hidden || document.documentElement.scrollWidth>innerWidth ||
                    !$('build-source').href.endsWith((code==='cloud'?'full-search':'transfer-'+code)+'.json') ||
                    !$('build-notes').href.endsWith('notes-'+code+'.json'))return false
                  $('more').scrollIntoView()
                  return [...document.querySelectorAll('#ledger .ledger-row:not(.by-device)')].slice(1).map(row=>
                    [...row.children].slice(1).map(cell=>Number(cell.textContent)))
                })()""")
                assert board == [[item["overall"][arm][k] for arm in ("control", "search")] for k in
                                 ("improved", "optimum", "candidates", "issues", "pages", "reversals")]
                split = await page.evaluate("""[...document.querySelectorAll('#ledger .by-device')].map(row=>
                    [...row.children].slice(1).map(cell=>cell.textContent))""")
                assert split == [[f"{item['devices'][device][arm]['improved']} / 18" for arm in ("control", "search")]
                                 for device in ("desktop", "mobile")]
                if name == "new3":
                    await shot("more")
        for index in range(5):
            await page.evaluate(f"photos[{index}].click();$('changes').scrollIntoView();true")
            assert await page.evaluate("""(() => {
              const i=photos.findIndex(b=>b.getAttribute('aria-pressed')==='true')
              if($('observation').firstElementChild.textContent!==photoNotes[i][0])return false
              for(const [side,b] of [...document.querySelectorAll('.demos .frame')].entries()){
                const expected=-10*(i*2+side)
                const img=b.querySelector('img')
                const rect=img.getBoundingClientRect(), clip=b.getBoundingClientRect()
                if(Math.abs((rect.x-clip.x)/rect.width*100-expected)>.1)return false
                b.click()
                const zoom=$('enlarge'), view=zoom.querySelector('img')
                if(!zoom.open || view.style.transform!==img.style.transform || !view.alt ||
                   zoom.scrollWidth>zoom.clientWidth || zoom.scrollHeight>zoom.clientHeight)return false
                $('closeZoom').click()
                if(zoom.open)return false
              }
              return document.documentElement.scrollWidth<=innerWidth
            })()"""), (width, index)
            if index == 2:
                await shot("changes")
                await page.evaluate("document.querySelectorAll('.demos .frame')[1].click();true")
                await shot("zoom")
                await page.send("Input.dispatchKeyEvent", dict(type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27))
                await page.send("Input.dispatchKeyEvent", dict(type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27))
                assert not await page.evaluate("$('enlarge').open")
        assert not page.errors and not page.blocked
        print("Checked", width, len(legal), "routes, both devices, all comparisons and zoom controls", flush=True)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=HERE)
    parser.add_argument("--preview-data", type=Path, help="exercise an incomplete layout using an earlier sweep")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    for size in [(1440,900),(390,844),(320,568)]:
        await check(*size, out, args.root.resolve(), args.preview_data)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    asyncio.run(main())
