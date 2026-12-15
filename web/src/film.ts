import type { components } from './generated/creator-api'

export type Film = components['schemas']['DevelopmentFilm']
export type Chapter = Film['chapters'][number]
export const chapterNames: Record<Chapter['kind'], string> = {
  idea: '创意起点', prototype: '原型', issue: '检查记录', play: '操作回放', failure: '失败现场',
  feedback: '真人观察', evolution: '版本演进', experiment: '设计尝试', showcase: '当前版本',
}
export function timing(film: Film) {
  let total = 0
  const starts = film.chapters.map(c => {
    const start = total
    total += c.seconds
    return start
  })
  return { total, starts }
}

export function sceneAt(film: Film, seconds: number) {
  const { total, starts } = timing(film)
  const cursor = Math.max(0, Math.min(total, seconds))
  let index = 0
  while (index < starts.length - 1 && cursor >= starts[index + 1]) index++
  const scene = film.chapters[index], images = scene.images ?? []
  const progress = (cursor - starts[index]) / scene.seconds
  // The final observation stays visible for the last quarter of the shot.
  const frame = Math.min(images.length - 1, Math.floor(progress * images.length / .75))
  return { scene, index, progress, cursor, total, frames: scene.comparison ? images : frame < 0 ? [] : [images[frame]] }
}

export function timecode(seconds: number) {
  return [Math.floor(seconds / 60), Math.floor(seconds % 60)].map(n => String(n).padStart(2, '0')).join(':')
}

export function fileTitle(film: Film) {
  return (film.project.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').trim().slice(0, 48) || '作品') + '-制作记录-' + film.revision.slice(0, 8)
}

/** Source indices of retained chapters that still use a removed image. */
export function reusedShots(film: Film, omitted: number[]) {
  if (!omitted.length) return []
  const removed = new Set(omitted.flatMap(i => film.chapters[i]?.images ?? []))
  return film.chapters.flatMap((c, i) =>
    !omitted.includes(i) && c.images?.some(image => removed.has(image)) ? [i] : [])
}

export function editFilm(film: Film, omitted: number[], captions: Record<number, string>): Film {
  const chapters = film.chapters.flatMap((c, i) => {
    if (omitted.includes(i)) return []
    if (!Object.hasOwn(captions, i)) return [c]
    // An intentionally blank caption must stay blank in both exports.
    const caption = captions[i].trim()
    const seconds = Math.max(4, Math.min(12, 2 + Math.round(Array.from(caption).length / 8)))
    return [{ ...c, caption, seconds }]
  })
  // Removing a chapter for privacy must not leave its original text in the report.
  return { ...film, chapters, diagnostics: omitted.length || Object.keys(captions).length ? [] : film.diagnostics }
}

export function offlineFilm(film: Film) {
  const payload = JSON.stringify({ ...film, ...timing(film), labels: chapterNames }).replace(/</g, '\\u003c')
  return `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>若境 · 游戏制作记录</title>
<style>
*{box-sizing:border-box}body{background:#0e1422;color:#eef3ff;font:16px/1.6 system-ui,sans-serif;max-width:940px;margin:auto;padding:24px;overflow-wrap:anywhere}
small,#source{color:#a5b7ce}h1,h2,p{margin:.35em 0}main,article{background:#192438;border:1px solid #2b3a52;border-radius:18px;padding:20px;margin:15px 0}
#stage{background:radial-gradient(circle at 80% 5%,#2f5469,transparent 70%),#10192c;display:flex;gap:8px;align-items:center;justify-content:center;aspect-ratio:16/8;overflow:hidden;border-radius:13px}
#stage img{height:100%;width:100%;min-width:0;object-fit:contain}#stage b{font-size:clamp(22px,4vw,42px);padding:28px;text-align:center;line-height:1.25}
nav,footer{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:14px 0}
button{font:inherit;color:#d6e4f1;background:#26354c;border:0;border-radius:10px;padding:8px 14px;cursor:pointer}button[aria-current=true],#play{background:#abecd9;color:#13243a}
input{flex:1;min-width:70px;accent-color:#abecd9}#tag{color:#abecd9}section{padding:8px 0}article{margin:8px 0}
</style></head><body>
<small>若境 RUOJING　/　开发纪录片</small><h1 id="project"></h1><small id="version"></small>
<main><div id="stage"></div><footer><button id="play">播放</button><input type="range" id="seek" min="0" step=".05" aria-label="进度"><small id="clock"></small></footer>
<small id="tag"></small><h2 id="title"></h2><p id="caption"></p><small id="source"></small></main>
<nav aria-label="章节"></nav><section id="report"></section>
<script id="film" type="application/json">${payload}</script>
<script>
'use strict'
const $=id=>document.getElementById(id), film=JSON.parse($('film').textContent)
const add=(parent,tag,copy)=>{const node=document.createElement(tag);node.textContent=copy;parent.append(node);return node}
$('project').textContent=film.project
$('version').textContent=film.revision.slice(0,8)+' · '+film.versions+' 份快照 · '+film.chapters.length+' 幕'
$('seek').max=film.total
let cursor=0,origin=0,playing=false,handle=0,current='',position=-1
const buttons=film.chapters.map((scene,i)=>{
  const button=add(document.querySelector('nav'),'button',String(i+1).padStart(2,'0')+' '+film.labels[scene.kind])
  button.onclick=()=>go(film.starts[i]);return button
})
function draw(t){
  cursor=Math.max(0,Math.min(film.total,t));$('seek').value=cursor
  $('clock').textContent=Math.floor(cursor)+' / '+film.total+' 秒'
  let i=0;while(i+1<film.starts.length&&cursor>=film.starts[i+1])i++
  const c=film.chapters[i],images=c.images||[],f=Math.min(images.length-1,Math.floor((cursor-film.starts[i])/c.seconds*images.length/.75))
  if(position!==i){
    position=i
    buttons.forEach((b,j)=>b.setAttribute('aria-current',String(i===j)))
    $('title').textContent=c.title;$('caption').textContent=c.caption;$('source').textContent=c.source
    $('tag').textContent=film.labels[c.kind]+(c.comparison?'　左 · 对照版　右 · 实验版':'')
  }
  const key=i+'-'+(c.comparison?0:f)
  if(current!==key){
    current=key;const s=$('stage');s.replaceChildren()
    if(!images.length)add(s,'b',c.title)
    else for(const data of (c.comparison?images:[images[f]])){
      const pic=add(s,'img','');pic.alt=c.title;pic.src='data:image/jpeg;base64,'+data
    }
  }
}
function go(t){origin=performance.now()-t*1000;draw(t)}
function stop(){cancelAnimationFrame(handle);playing=false;$('play').textContent=cursor>=film.total?'重播':'播放'}
function tick(){draw((performance.now()-origin)/1000);if(cursor>=film.total)stop();else handle=requestAnimationFrame(tick)}
$('play').onclick=()=>{if(playing){stop();return}playing=true;go(cursor>=film.total?0:cursor);$('play').textContent='暂停';tick()}
$('seek').oninput=()=>go(Number($('seek').value))
if(film.diagnostics.length)add($('report'),'h2','诊断与复验建议')
for(const d of film.diagnostics){const item=add($('report'),'article','');add(item,'b',d.title);add(item,'p',d.detail);add(item,'small',d.next_step)}
for(const w of film.warnings)add($('report'),'p',w)
add($('report'),'small','按已保存材料和运行观测整理，实际操作画面经过抽帧。内容不作为交付验收。')
draw(0)
</script></body></html>`
}
