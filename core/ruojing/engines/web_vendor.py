"""Public APIs of the bundled Web kit. Looking up a signature never reads a project file."""

# The short lines go in the 2D maker guide. Examples stay behind lookup_api.
MODULES = {
    "bootstrap": (
        ("bootstrapGame",),
        "await bootstrapGame({inspect,onSuspend,async init({tuning,audio,rule}){…}})，先备好 tuning.json。",
        "inspect 与 init 必填。inspect() 同步返回游戏状态，init 可返回清理函数。"
        "可选 selfTests、onTuning(id,value)、onPauseForEdit、audioOptions。"
        "tuning.speed 等是数值。用真实手势调用 audio.startMusic()。返回 {tuning,audio,dispose}。",
    ),
    "production": (
        ("loadTuning", "trackMeshAsset", "createGameAudio"),
        "独立调参用 await loadTuning(url,onChange)，bootstrap 已加载。",
        "默认读取根目录 tuning.json 的 parameters 数组，返回按 id 索引的数值对象。"
        "修改合法时更新该对象并通知 onChange(id,value)。另有 trackMeshAsset(object,url) 和 createGameAudio({notes})。",
    ),
    "synth": (
        ("createSynthAudio",),
        "独立音频用 createSynthAudio({mood,tempo})。已有 bootstrap 时复用 audio。",
        "mood 可选 arcade、cozy、mystery、tense。初始化可 await audio.prepare()，手势后 startMusic()。"
        "audio.play('hit',{pitch:1,volume:1}) 也接受频率或 jump、land、explode、coin、powerup、click、"
        "error、win、lose、dash、step。用 mute(!audio.muted)、setIntensity(0.5)、stopMusic()、dispose()。",
    ),
    "juice": (
        ("createJuice",),
        "createJuice() 提供 impact(x,y)、shake(amount)、consumeDt(dt)、update(dt)、render(ctx)，时间用秒。",
        "玩法用 consumeDt(dt) 的返回值推进，表现用原 dt 更新。命中可调用 impact(x,y,{tier:'hit',color,text})。"
        "另有 hitstop(seconds)、cameraOffset()、burst(x,y)、popup(x,y,text)、flash()、reset()。",
    ),
    "ui": (
        ("createGameUI",),
        "createGameUI({hud,controls,onControlChange}) 配 vendor/ruojing-ui.css，返回 setHud、setPhase、showResult 等。",
        "hud 传 [{id:'score',label:'分数',value:0}]，controls 可选 dpad、lr、joystick。"
        "回调有 onStart、onPause(paused)、onRestart、onMuteToggle(muted)、onControlChange({x,y,buttons},id)。"
        "实例用 setHud({score})、setPhase(phase)、showResult({won,title,summary})、destroy()。",
    ),
    "coplay": (
        ("createCoPlay",),
        "共创优先使用 bootstrap 传入的 rule(id,label,conditions,source)。",
        "底层 createCoPlay({signal,audio,onPauseForEdit}) 返回 rule。初始化时声明 "
        "const safe=rule('safe','落点安全',['未破裂','有体力'],'src/main.js')，在原判定处用 safe(!broken,energy>0)。"
        "按顺序传布尔值，只替换等价的全满足判断。自定义时钟在 onPauseForEdit 暂停并返回恢复函数。",
    ),
    "movement": (
        ("bindMovementKeyboard",),
        "bindMovementKeyboard({onPress,onSuspend}) 提供 x、y、clear()、dispose()。",
        "逐帧读方向，失焦清空输入并触发 onSuspend。销毁时调用 dispose() 解绑。",
    ),
}


def vendor_index(*, silent=False):
    lines = ["从 src/main.js 具名导入 ../vendor/ruojing-<模块名>.js。按需用 lookup_api(query=\"vendor\") "
             "或查导出名，通常无需通读源码。旧版或改过的文件以工程为准，编辑前先 read_file。"]
    for name, (_, brief, _) in MODULES.items():
        if not (silent and name == "synth"):
            lines.append(f"- {name} · {brief}")
    return "\n".join(lines)


def lookup_vendor(query):
    key = query.strip().casefold()
    if key == "vendor":
        return vendor_index()
    file = key.replace("\\", "/").rsplit("/", 1)[-1].removeprefix("ruojing-").removesuffix(".js")
    for name, (exports, brief, detail) in MODULES.items():
        if file == name or key in (symbol.casefold() for symbol in exports):
            return (f"若境内置版 vendor/ruojing-{name}.js，旧版或改过的文件以工程为准。\n"
                    f"import {{{', '.join(exports)}}} from '../vendor/ruojing-{name}.js'\n{brief}\n{detail}")
    return None
