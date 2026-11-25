"""Static, dependency-free gallery pages with relative links for subdirectory hosting."""
import html


GALLERY_CSS = '''
:root{color-scheme:dark;font-family:system-ui,-apple-system,sans-serif;background:#10121b;color:#f1f2f8}
*{box-sizing:border-box}body{margin:0}main{max-width:1160px;margin:auto;padding:32px max(20px,env(safe-area-inset-right)) 48px max(20px,env(safe-area-inset-left))}
a{color:inherit;text-decoration:none}button,input,select{font:inherit;color:inherit}button,input,select{border:1px solid #43495f;border-radius:12px;background:#1b2030;padding:12px;min-height:44px}
button{cursor:pointer}button:hover{background:#2a3045}a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #b3a6ff;outline-offset:4px}
.skip{position:fixed;top:8px;left:8px;transform:translateY(-200%);padding:12px;background:#33295d;z-index:2}.skip:focus{transform:none}
.masthead{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;border-bottom:1px solid #303549;padding-bottom:20px}.brand{font-weight:650;letter-spacing:.08em}.brand span{color:#b9a8ff}
.hero{padding:44px 0 30px;max-width:760px}.eyebrow{font-size:12px;letter-spacing:.12em;color:#aeb7d0}.hero h1{font-size:clamp(30px,5vw,54px);letter-spacing:-.03em;margin:12px 0;line-height:1.2;overflow-wrap:anywhere}.hero p{color:#b7bfd5;line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere}
.toolbar{display:flex;align-items:end;flex-wrap:wrap;gap:12px;margin-bottom:14px}.toolbar label{display:flex;flex-direction:column;gap:8px;font-size:13px;color:#c1c9df}.search{flex:1;min-width:180px}.toolbar input{width:100%}.count{color:#aeb7d0;font-size:13px;margin:14px 0 20px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:20px}.card{min-width:0;background:#1a1e2c;border:1px solid #34394d;border-radius:20px;overflow:hidden;display:flex;flex-direction:column}.card:hover{border-color:#9e8df0}.card[hidden]{display:none}
.art{height:160px;position:relative;display:flex;align-items:center;justify-content:center;background:radial-gradient(ellipse at 80% 10%,#7662b6,transparent 75%),#302448;color:#f4eaff}.tone-1{background:radial-gradient(ellipse at 80% 10%,#34877f,transparent 75%),#173c48}.tone-2{background:radial-gradient(ellipse at 80% 10%,#4d74b1,transparent 75%),#24324f}.tone-3{background:radial-gradient(ellipse at 80% 10%,#a47844,transparent 75%),#49352c}.art strong{font-size:52px;letter-spacing:.12em}.art img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}.dimension{position:absolute;z-index:1;top:16px;left:16px;font-size:12px;border:1px solid #ffffff45;border-radius:20px;padding:5px 10px;background:#15182755}
.body{padding:20px;flex:1;display:flex;flex-direction:column}.scope{font-size:12px;color:#b7a6ff}.body h2{font-size:21px;line-height:1.4;margin:9px 0;overflow-wrap:anywhere}.body p{font-size:14px;color:#b7bfd5;line-height:1.7;margin:0 0 24px;overflow-wrap:anywhere;white-space:pre-wrap}.card-footer{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-top:auto;font-size:12px;color:#aeb7d0}.play{font-size:14px;font-weight:600;color:#e5dfff}
.empty{padding:40px 20px;border:1px dashed #43495f;border-radius:18px;text-align:center;color:#c1c9df}.empty p{line-height:1.7}footer{margin-top:36px;border-top:1px solid #303549;padding-top:20px;color:#aeb7d0;font-size:12px;line-height:1.8}.share-status{font-size:13px;color:#c1c9df}
@media(max-width:600px){main{padding-top:max(20px,env(safe-area-inset-top))}.hero{padding:28px 0 20px}.toolbar label{flex:1}.toolbar select{width:100%}.grid{gap:16px}.art{height:150px}}
'''

GALLERY_JS = '''
const search = document.querySelector('#search');
const scope = document.querySelector('#scope');
const cards = [...document.querySelectorAll('.card')];
const count = document.querySelector('#count');
function filter() {
  const query = search.value.trim().toLocaleLowerCase();
  let visible = 0;
  for (const card of cards) {
    const text = card.querySelector('.body').textContent.toLocaleLowerCase();
    card.hidden = !text.includes(query) || (scope.value !== 'all' && card.dataset.scope !== scope.value);
    if (!card.hidden) visible++;
  }
  count.textContent = `显示 ${visible} / ${cards.length} 个作品`;
  document.querySelector('#empty').hidden = visible > 0;
  const queryState = new URLSearchParams(location.search);
  if (search.value) queryState.set('q', search.value); else queryState.delete('q');
  if (scope.value !== 'all') queryState.set('scope', scope.value); else queryState.delete('scope');
  history.replaceState(null, '', location.pathname + (queryState.size ? '?' + queryState : '') + location.hash);
}
const initial = new URLSearchParams(location.search);
search.value = initial.get('q') || '';
scope.value = ['trial', 'full'].includes(initial.get('scope')) ? initial.get('scope') : 'all';
search.addEventListener('input', filter);
scope.addEventListener('change', filter);
document.querySelector('#reset').addEventListener('click', () => { search.value = ''; scope.value = 'all'; filter(); search.focus(); });
filter();
document.querySelector('#share').addEventListener('click', async () => {
  const message = document.querySelector('#share-status');
  try {
    if (navigator.share) await navigator.share({title: document.title, url: location.href});
    else if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(location.href); message.textContent = '画廊链接已复制'; }
    else message.textContent = '复制浏览器地址栏中的链接即可分享';
  } catch (error) { if (error.name !== 'AbortError') message.textContent = '请复制浏览器地址栏中的链接'; }
});
'''


def gallery_page(title, description, games):
    cards = []
    for index, game in enumerate(games):
        name = html.escape(game['title'])
        summary = html.escape(game['description'] or '打开作品，开始体验。')
        label = '免费试玩版' if game['scope'] == 'trial' else '公开完整版'
        platform = f"{game['dimension'].upper()} · WEB" if game.get('dimension') else 'WEB'
        art = (f'<img src="./{game["cover"]}" alt="" loading="lazy">' if game.get('cover')
               else f'<strong>{html.escape(game["title"][:2])}</strong>')
        cards.append(f'''<a class="card" data-scope="{game['scope']}" href="./{game['entry']}" aria-label="试玩：{name}">
<div class="art tone-{index % 4}" aria-hidden="true"><span class="dimension">{platform}</span>{art}</div>
<div class="body"><span class="scope">{label}</span><h2>{name}</h2><p>{summary}</p><div class="card-footer"><span>版本 {game['revision'][:12]}</span><span class="play">立即试玩 ↗</span></div></div></a>''')
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{html.escape(title)}</title><meta name="description" content="{html.escape(description)}"><link rel="stylesheet" href="./gallery.css"><script src="./gallery.js" defer></script></head>
<body><a class="skip" href="#games">跳转到作品</a><main><header class="masthead"><div class="brand"><span>若境</span> / 作品画廊</div><div><button id="share" type="button">分享画廊 ↗</button> <span class="share-status" id="share-status" role="status"></span></div></header>
<section class="hero"><div class="eyebrow">MADE TO BE PLAYED</div><h1>{html.escape(title)}</h1><p>{html.escape(description)}</p></section>
<div class="toolbar"><label class="search" for="search">找一个想玩的游戏<input id="search" type="search" placeholder="搜索作品名称或简介" aria-controls="games"></label><label for="scope">公开内容<select id="scope" aria-controls="games"><option value="all">全部作品</option><option value="trial">免费试玩版</option><option value="full">公开完整版</option></select></label></div>
<p id="count" class="count" role="status">{len(games)} 个作品</p><div id="games" class="grid" tabindex="-1">{''.join(cards)}</div>
<div id="empty" class="empty"{' hidden' if games else ''}><h2>{'没有找到匹配的作品' if games else '暂时没有已发布的作品'}</h2><button id="reset" type="button"{'' if games else ' hidden'}>清除筛选</button></div>
<noscript><p>搜索需要启用 JavaScript。下方作品链接仍可直接打开。</p></noscript>
<footer>使用若境创作 · 每个作品均为固定版本<br>选择作品进入游戏，无需安装创作工具。</footer></main></body></html>'''
