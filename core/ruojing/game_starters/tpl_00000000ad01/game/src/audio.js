// Synthesised instruments and an adaptive score, on separate buses.
const db = x => 10**(x/20)
const note = n => 440*2**((n-69)/12)
export function soundtrack(settings){
  let ctx,master,music,sfx,noise,beat=0,next=0,intensity=0,lastHit=-1
  function bus(parent,level) {
    const g=ctx.createGain()
    g.gain.value=db(level)
    g.connect(parent)
    return g
  }
  function mix() {
    if(!ctx)return
    const now=ctx.currentTime
    music.gain.cancelScheduledValues(now)
    music.gain.setTargetAtTime(settings.music&&!settings.muted?db(-11):0,now,.022)
    sfx.gain.setTargetAtTime(settings.sound&&!settings.muted?db(-6):0,now,.015)
    master.gain.setTargetAtTime(document.hidden?0:db(-3),now,.02)
  }
  function unlock(){
    if(!ctx && window.AudioContext){
      ctx=new AudioContext()
      const limiter=ctx.createDynamicsCompressor()
      limiter.threshold.value=-8
      limiter.knee.value=12
      limiter.ratio.value=8
      limiter.connect(ctx.destination)
      master=bus(limiter,-3)
      music=bus(master,-11)
      sfx=bus(master,-6)
      noise=ctx.createBuffer(1,ctx.sampleRate,ctx.sampleRate)
      const data=noise.getChannelData(0)
      for(let i=0;i<data.length;i++)data[i]=Math.random()*2-1
      mix()
      document.addEventListener('visibilitychange',mix)
      setInterval(sequence,55)
    }
    if(ctx?.state==='suspended')ctx.resume().catch(()=>{})
  }
  function tone(channel,hz,when,length,volume,shape='sine',end=hz,attack=.007) {
    const o=ctx.createOscillator(),g=ctx.createGain()
    o.type=shape
    o.frequency.setValueAtTime(hz,when)
    o.frequency.exponentialRampToValueAtTime(end,when+length)
    g.gain.setValueAtTime(.0001,when)
    g.gain.exponentialRampToValueAtTime(volume,when+attack)
    g.gain.exponentialRampToValueAtTime(.0001,when+length)
    o.connect(g).connect(channel)
    o.start(when)
    o.stop(when+length+.012)
  }
  function rush(channel,hz,when,length,volume) {
    const b=ctx.createBufferSource(),filter=ctx.createBiquadFilter(),g=ctx.createGain()
    b.buffer=noise
    filter.type='bandpass'
    filter.frequency.setValueAtTime(hz,when)
    filter.frequency.exponentialRampToValueAtTime(hz*.3,when+length)
    g.gain.setValueAtTime(volume,when)
    g.gain.exponentialRampToValueAtTime(.0001,when+length)
    b.connect(filter).connect(g).connect(channel)
    b.start(when)
    b.stop(when+length)
  }

  // Eight chord ostinato. Extra bass and percussion join on combat beats.
  const chords=[[50,57,65,69],[46,53,60,65],[53,60,64,69],[48,55,62,64],
                [50,57,64,65],[43,50,58,65],[46,53,60,65],[45,52,59,61]]
  function sequence(){
    if(ctx.state!=='running'||document.hidden||settings.muted||!settings.music)return
    if(next<ctx.currentTime)next=ctx.currentTime+.03
    while(next<ctx.currentTime+.16){
      const part=beat%8,chord=chords[Math.floor(beat/8)%chords.length]
      if(part===0)for(const n of chord)tone(music,note(n),next,3.1,.079,'triangle',note(n)*1.002,.23)
      if(part%2===0||intensity>=1){
        const n=chord[[1,2,3,2,0,1,3,2][part]]+(beat%32===20?24:12)
        tone(music,note(n),next,1.32,.125)
        tone(music,note(n)*2.002,next,.47,.022)
        tone(music,note(n),next+.41,.8,.035)
      }
      if(intensity>0){
        if([0,3,4,6].includes(part))tone(music,note(chord[0]-12),next,.64,.25,'triangle')
        if(part%4===0||(part===7&&intensity>1))tone(music,122,next,.28,.36,'sine',43)
        if(part%4===2)rush(music,1450,next,.19,.16)
        if(intensity>1||part%2===1)rush(music,7400,next,.087,.085)
      }
      beat=(beat+1)%128
      next+=60/106/2
    }
  }
  const cues={
    gate:[57,64,74],tide:[74,69,64],select:[76,81],deploy:[57,64,69,76],start:[50,57,62,69],recall:[76,64],
    ready:[81,88],skill:[69,76,81,88],heal:[76,83],wave:[53,60,65],
    won:[60,64,67,72,76,79,84],lost:[57,53,50,45],rage:[35,42,35],boss:[38,50,45],
    leak:[63,56,51],fallen:[55,50],notYet:[45,44],
  }
  function play(kind,id=0) {
    if(!ctx||settings.muted||!settings.sound)return
    const t=ctx.currentTime
    if(kind==='hit'||kind==='strike'){
      if(t-lastHit<.065)return
      lastHit=t
      const hz=(kind==='strike'?94:[293,560,129,650,415,207][id])*(.95+.1*Math.random())
      rush(sfx,hz*5,t,.16,.17)
      tone(sfx,hz,t,.15,.15,'triangle',hz*.42)
    }else if(cues[kind]){
      const end=['won','lost'].includes(kind)
      const major=['deploy','skill','leak','boss'].includes(kind)||end
      const gap=end?.14:major?.075:.052
      cues[kind].forEach((n,i)=>{
        tone(sfx,note(n),t+i*gap,end?1.12:.49,major?.19:.095,'sine')
        tone(sfx,note(n+12),t+i*gap,.28,.035,'triangle')
      })
      if(major){
        rush(sfx,1100,t,.42,.22)
        tone(sfx,190,t,.34,.27,'sine',52)
        if(settings.music){
          music.gain.cancelScheduledValues(t)
          music.gain.setTargetAtTime(db(-20),t,.041)
          music.gain.setTargetAtTime(db(-11),t+.28,.21)
        }
      }
    }
  }
  return {unlock,mix,play,level(n){intensity=n}}
}
