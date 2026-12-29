"""Testes com vídeos simulados. Não usa a câmara nem envia e-mails."""
import sys,subprocess,smtplib,os,tomllib
from datetime import datetime
from pathlib import Path
sys.path.insert(0,'/app'); os.chdir('/tmp'); Path('data').mkdir()
import numpy as np, monitor as m
from PIL import Image, ImageDraw
rng=np.random.default_rng(1)
spots=[(a,r) for a,r in zip(rng.uniform(0,6.28,400),130*np.sqrt(rng.uniform(0,1,400)))]
def scene(g,ir,dog=None):
    im=Image.new('RGB',(1280,720),(90,80,70)); d=ImageDraw.Draw(im)
    d.ellipse((487,207,793,513),fill=(215,212,205))
    for i,(a,r) in enumerate(spots[:int(g*2.5)]):
        x,y=640+r*np.cos(a),360+r*np.sin(a); c=110+(i*37)%50
        d.ellipse((x-8,y-8,x+8,y+8),fill=(c,int(c*.7),int(c*.4)))
    if dog is not None:
        d.ellipse((500+dog,150,800+dog,560),fill=(60,45,30))
        for k in range(40): d.line((520+dog+k*6,200,530+dog+k*6,500),fill=(95,75,50),width=2)
    a=np.asarray(im).astype(float)
    if ir: a=np.repeat(a.mean(2,keepdims=True),3,2)*.8
    n=rng.normal(0,2.5,(720,1280,1)); return np.clip(a+n,0,255).astype(np.uint8)
def video(name,f,secs,ir=False):
    p=subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s','1280x720','-r','2','-i','-','-c:v','libx264','-preset','ultrafast','-crf','26','-pix_fmt','yuv420p',name],stdin=subprocess.PIPE)
    for i in range(secs*2): g,dog=f(i/2); p.stdin.write(scene(g,ir,dog).tobytes())
    p.stdin.close(); p.wait()
cfg=tomllib.loads(Path('/app/config.toml').read_text()); cfg['camera']['after_seconds']=40
sent=[]
class S:
    def __init__(s,*a,**k):pass
    def __enter__(s):return s
    def __exit__(s,*a):pass
    def login(s,*a):pass
    def send_message(s,x): sent.append((x['Subject'],len(list(x.iter_attachments()))))
smtplib.SMTP_SSL=S
import json
cal={}
for ir in (0,1):
    for g in (0,25,50,60,100):
        video('c.mp4',lambda t:(g,None),3,ir); fs=list(m.frames('c.mp4',3)); mode=m.light_mode(fs[-1])
        cal.setdefault(mode,{})[str(g)]=float(np.median([m.food_score(m.bowl_gray(x,cfg['bowl']),8.0) for x in fs]))
print(cal); m.CALIBRATION.write_text(json.dumps(cal))
wob=lambda t:int(60*np.sin(t*5))
T={'normal':(lambda t:(50*(t>60),None),0,0),'normal IV':(lambda t:(50*(t>60),None),1,0),
'nada':(lambda t:(0,None),0,1),'nada IV':(lambda t:(0,None),1,1),'pouco 20g':(lambda t:(20*(t>60),None),0,1),
'sobras 25 + 50':(lambda t:(25+50*(t>60),None),0,0),
'come aos 5s':(lambda t:(50*(t>60),wob(t) if t>65 else None),0,0),
'come logo':(lambda t:(50*(t>60),wob(t) if t>60 else None),0,1),
'nada + cao a mexer':(lambda t:(0,wob(t) if t>62 else None),0,1),
'nada + cao parado':(lambda t:(0,0 if t>62 else None),0,1),
'nada + cao parado IV':(lambda t:(0,0 if t>62 else None),1,1),
'nada + cao parado de lado':(lambda t:(0,150 if t>62 else None),0,1),
'cao parado no inicio, sai':(lambda t:(50*(t>60),0 if t<10 else None),0,0),
'cao parado sempre':(lambda t:(0,0),0,1),
'dose dupla':(lambda t:(100*(t>60),None),0,0)}
bad=0
for n,(f,ir,want) in T.items():
    video('v.mp4',f,100,ir); cfg['camera']['url']='v.mp4'; k=len(sent); m.check(cfg,50,n)
    got=len(sent)-k; bad+=want is not None and got!=want; print('   ->','INFO' if want is None else 'PASS' if got==want else 'FAIL',sent[k:])
cfg['camera']['url']='nao_existe.mp4'; m.check(cfg,50,'camara morta'); print(sent[-1])
ms=cfg['meals']
for h in ((5,0),(6,0),(22,59),(23,30)): print(h,m.next_meal(ms,datetime(2026,12,29,*h))[0])
print('FALHAS:',bad); sys.exit(bad>0)
