import { spawn } from 'node:child_process'
import { mkdir, writeFile, copyFile } from 'node:fs/promises'
import { once } from 'node:events'
import path from 'node:path'
import { studio, home, cache, ffmpeg } from './studio.mjs'

const mode=process.argv[2] || 'review'
const final=mode==='master'
const review=path.join(cache,'review')
const draft=path.join(cache,'master.mp4')
const keyBeats=[.78,1.64,3.35,5.63,7.43,10.09,12.51,14.74,16.95,18.5,21.68,24.83,26.97,29.66,31.84,33.64,36.87,39.83,41.92,43.1,45.61,47.93,49.57,52.17,54.39,55.45,57.41,62.73,65.86,67.15,68.94,70.86,73.87,74.81,76.89,78.55,80.35,82.84,85.25,87.42,90.65,92.56,94.28,96.89,98.57,100.3,102.5,103.53,105.98,107.79,109.45,112.75,116.81,119.23,121.01,122.88,124.78,127.02,130.5,133.77,134.83,135.7,136.9,140.22,144.94,149.23,153.51,157.2,162.27,166.24,169.61,171.42,172.87,174.69,177.23,179.96,182.75,185.23,187.51,190.48]
const frames=final ? Array.from({length:5400},(_,index)=>index) : (process.argv.length>3?process.argv.slice(3).map(Number):keyBeats).map(beat=>Math.round(beat*28.125))
await mkdir(review,{recursive:true})
let encoder,closed,next=0
const output=path.join(home,'若境_RuoJing_90s.mp4')
const cover=path.join(home,'若境_封面.jpg')
async function receive(id,data) {
  if(!/^-?\d+$/.test(id) || data.length<5000) throw Error('Invalid frame '+id)
  if(id==='-1') return writeFile(cover,data)
  if(!final) return writeFile(path.join(review,`${id.padStart(4,'0')}.jpg`),data)
  if(Number(id)!==next) throw Error(`Sequence expected ${next}, received ${id}`)
  if (!encoder.stdin.write(data)) await once(encoder.stdin,'drain')
  next++
}
const page=await studio({receive,label:mode})
const start=Date.now()
try {
  await page.navigate('/src/film.html')
  await page.until('window.ready')
  await page.evaluate('batch([-1])')
  if(final){
    encoder=spawn(ffmpeg,['-hide_banner','-loglevel','error','-y','-f','image2pipe','-framerate','60','-vcodec','mjpeg','-i','pipe:0',
      '-i',path.join(cache,'score.wav'),'-map','0:v','-map','1:a','-vf','scale=1920:1080:in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709:flags=lanczos+accurate_rnd,format=yuv420p,setsar=1',
      '-c:v','libx264','-threads','12','-preset','medium','-crf','15','-pix_fmt','yuv420p','-profile:v','high','-level:v','4.2','-g','120',
      '-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-c:a','aac','-b:a','256k','-af','volume=-3.5dB','-ar','48000',
      '-movflags','+faststart','-metadata','title=若境 RuoJing｜从一个念头，到一个世界','-metadata','artist=若境 RuoJing','-t','90',draft],
      {windowsHide:true,stdio:['pipe','inherit','inherit']})
    closed=once(encoder,'close')
  }
  const block=final?90:20
  for(let base=0;base<frames.length;base+=block){
    const batch=frames.slice(base,base+block)
    await page.evaluate(`batch(${JSON.stringify(batch)})`)
    if(base%450===0||base+block>=frames.length)console.log(mode,base+batch.length,'/',frames.length,Math.round((Date.now()-start)/1000)+' s')
  }
  if(final){
    encoder.stdin.end()
    const [status]=await closed
    if (status!==0 || next!==5400) throw Error('Encoding stopped at '+next)
    await copyFile(draft,output)
    console.log(output)
  }
} finally {
  if(encoder?.exitCode===null)encoder.kill()
  await page.close()
}
