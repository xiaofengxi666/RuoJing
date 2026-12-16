"""Tiny original GLB and Three.js game for isolated GameMind media checks."""
import struct

from ruojing.modeling.gltf import write_glb


def animated(*, images=(), duration=1.0, extra_events=()):
    """A small triangle with an animated translation, exported as an actual binary GLB."""
    blob = struct.pack("<17f", 0, duration, 0, 0, 0, 0, .5, 0, -.5, -.5, 0, .5, -.5, 0, 0, .5, 0)
    doc = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=[0])], nodes=[dict(name="Kite", mesh=0)],
               images=[dict(uri=src) for src in images],
               materials=[dict(name="Paper")], meshes=[dict(primitives=[dict(attributes=dict(POSITION=2), material=0)])],
               buffers=[dict(byteLength=len(blob))],
               bufferViews=[dict(buffer=0, byteOffset=offset, byteLength=size) for offset, size in [(0, 8), (8, 24), (32, 36)]],
               accessors=[dict(bufferView=0, componentType=5126, count=2, type="SCALAR", min=[0], max=[duration]),
                          dict(bufferView=1, componentType=5126, count=2, type="VEC3"),
                          dict(bufferView=2, componentType=5126, count=3, type="VEC3", min=[-.5, -.5, 0], max=[.5, .5, 0])],
               animations=[dict(name="Rise", samplers=[dict(input=0, output=1)],
                                channels=[dict(sampler=0, target=dict(node=0, path="translation"))],
                                extras=dict(events=[dict(event="lift", time_ms=250), *extra_events]))])
    return write_glb(doc, blob)


def install_flight(svc, pid):
    store = svc.storage
    svc.ensure_scaffold(pid)
    path = store.new_asset_path(pid, "model", ".glb", "kite")
    path.write_bytes(animated())
    asset = store.add_asset(pid, "model", path, name="风筝", source="test")
    svc.import_asset(pid, asset["id"], "kite.glb")
    store.write_game_file(pid, "index.html", """<!doctype html><script>window.__ruojingReady=false</script>
<script type="importmap">{"imports":{"three":"./vendor/three/three.module.js","three/addons/":"./vendor/three/addons/"}}</script>
<style>
body{margin:0;background:radial-gradient(ellipse at 50% 40%,#284e75,#101731);display:grid;color:#fff;
place-items:center;align-content:center;height:100vh;font:22px system-ui}
h1{margin:0;font-weight:500;letter-spacing:.25em} output{color:#ffd784}small{color:#c5d5fb}
</style>
<body><h1>风筝升空</h1><small>按空格键，让风筝升高</small><script type="module">
import * as T from "three";
import {loadModel} from "./vendor/ruojing-models.js";
const scene=new T.Scene(), camera=new T.OrthographicCamera(-1,1,1,-1,.1,10), renderer=new T.WebGLRenderer({alpha:true,antialias:true});
renderer.setSize(320,320); document.body.append(renderer.domElement); camera.position.z=2;
scene.add(new T.AmbientLight(0xffffff,2));
const gltf=await loadModel("kite.glb",scene);
gltf.scene.children[0].material = new T.MeshBasicMaterial({color:0xffda89,side:T.DoubleSide});
const output=document.createElement("output"); document.body.append(output);
const mixer=new T.AnimationMixer(gltf.scene), action=mixer.clipAction(gltf.animations[0]);
let score=0, events=[];
const draw=()=>{output.textContent="升空 "+score+" 次";renderer.render(scene,camera); requestAnimationFrame(draw)}; draw();
addEventListener("keydown",e=>{if(e.code==="Space"){
  action.play(); mixer.setTime(.25); score++;
  events.push({seq:score,event:"lift",target:"kite.glb",clip:"Rise",time_ms:action.time*1000});
}});
window.__ruojingInspect=()=>({score,event_seq:score,events});
window.__ruojingReady=true;
</script>""")
