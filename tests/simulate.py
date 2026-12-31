"""Tests with simulated videos. Does not use the camera."""
import sys,subprocess,os,tomllib,contextlib,io
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0,'/app'); os.chdir('/tmp'); Path('data').mkdir()
import numpy as np, monitor as m
from PIL import Image, ImageDraw
rng=np.random.default_rng(1)
spots=[(a,r) for a,r in zip(rng.uniform(0,6.28,400),130*np.sqrt(rng.uniform(0,1,400)))]
def scene(g,ir,dog=None,move=(0,0)):
    im=Image.new('RGB',(1280,720),(90,80,70)); d=ImageDraw.Draw(im)
    wall=(80,65,50) if g>=40 else (190,190,190)  # shiny wall that reflects the food
    d.ellipse((440,160,840,560),fill=wall); d.ellipse((487,207,793,513),fill=(215,212,205))
    for i,(a,r) in enumerate(spots[:int(g*2.5)]):
        x,y=640+r*np.cos(a),360+r*np.sin(a); c=110+(i*37)%50
        d.ellipse((x-8,y-8,x+8,y+8),fill=(c,int(c*.7),int(c*.4)))
    if move!=(0,0): im=im.transform(im.size,Image.AFFINE,(1,0,-move[0],0,1,-move[1]),fillcolor=(90,80,70)); d=ImageDraw.Draw(im)
    if dog is not None:
        d.line((650+dog,360,1280,650),fill=(60,45,30),width=260)  # body
        d.ellipse((500+dog,150,800+dog,560),fill=(60,45,30))
        for k in range(40): d.line((520+dog+k*6,200,530+dog+k*6,500),fill=(95,75,50),width=2)
    a=np.asarray(im).astype(float)
    if ir: a=np.repeat(a.mean(2,keepdims=True),3,2)*.8
    n=rng.normal(0,2.5,(720,1280,1)); return np.clip(a+n,0,255).astype(np.uint8)
def video(name,f,secs,ir=False,move=(0,0)):
    p=subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s','1280x720','-r','2','-i','-','-c:v','libx264','-preset','ultrafast','-crf','26','-pix_fmt','yuv420p',name],stdin=subprocess.PIPE)
    for i in range(secs*2): g,dog=f(i/2); p.stdin.write(scene(g,ir,dog,move).tobytes())
    p.stdin.close(); p.wait()
cfg=tomllib.loads(Path('/app/config.toml').read_text()); cfg['camera']['after_seconds']=40
import json
cal={}
for ir in (0,1):
    for g in (0,25,50,60,100):
        video('c.mp4',lambda t:(g,None),3,ir); fs=list(m.frames('c.mp4',3)); mode=m.light_mode(fs[-1])
        if g==0: Image.fromarray(fs[-1].mean(2).astype(np.uint8)).save(m.reference_path(mode))
        cal.setdefault(mode,{})[str(g)]=float(np.median([m.food_score(m.bowl_gray(x,cfg['bowl']),8.0) for x in fs]))
print(cal); m.CALIBRATION.write_text(json.dumps(cal))
wob=lambda t:int(60*np.sin(t*5))
T={'normal':(lambda t:(50*(t>60),None),0,(0,)),'normal IR':(lambda t:(50*(t>60),None),1,(0,)),
'nothing':(lambda t:(0,None),0,(1,)),'nothing IR':(lambda t:(0,None),1,(1,)),'too little 20g':(lambda t:(20*(t>60),None),0,(1,)),
'leftovers 25 + 50':(lambda t:(25+50*(t>60),None),0,(0,)),
'eats after 5s':(lambda t:(50*(t>60),wob(t) if t>65 else None),0,(0,)),
'eats right away':(lambda t:(50*(t>60),wob(t) if t>60 else None),0,(2,)),
'nothing + moving dog':(lambda t:(0,wob(t) if t>62 else None),0,(2,)),
'nothing + still dog':(lambda t:(0,0 if t>62 else None),0,(2,)),
'nothing + still dog IR':(lambda t:(0,0 if t>62 else None),1,(2,)),
'nothing + still dog to the side':(lambda t:(0,150 if t>62 else None),0,(2,)),
'still dog at first, leaves':(lambda t:(50*(t>60),0 if t<10 else None),0,(0,)),
'still dog the whole time':(lambda t:(0,0),0,(2,)),
'double portion':(lambda t:(100*(t>60),None),0,(0,)),
'moved bowl':(lambda t:(50*(t>60),None),0,(0,),(18,-12)),'moved bowl IR':(lambda t:(50*(t>60),None),1,(0,),(-20,15)),
'moved bowl, nothing':(lambda t:(0,None),0,(1,),(18,-12)),
'bowl moved too far':(lambda t:(50*(t>60),None),0,(2,),(200,0))}
def case(n):
    f,ir,want,*move=T[n]; name=f'v{list(T).index(n)}.mp4'; out=io.StringIO()
    video(name,f,100,ir,*move); cfg['camera']['url']=name
    with contextlib.redirect_stdout(out): got=m.check(cfg,50)
    os.remove(name); return got in want,f"{'PASS' if got in want else 'FAIL'} {n}: {got} | {out.getvalue().splitlines()[0]}"
bad=0
with ProcessPoolExecutor(8) as pool:
    for ok,line in pool.map(case,T): bad+=not ok; print(line,flush=True)
cfg['camera']['url']='missing.mp4'; got=m.check(cfg,50); bad+=got!=1; print('dead camera',got)
# The code must reach the process, because that is what the scheduler sees.
Path('config.toml').write_text(Path('/app/config.toml').read_text().replace('rtsp://','missing://'))
got=subprocess.run([sys.executable,'/app/monitor.py','check','50']).returncode; bad+=got!=1; print('process',got)
print('FAILURES:',bad); sys.exit(bad>0)
