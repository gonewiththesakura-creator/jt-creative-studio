import sys, json, time, pathlib, threading
sys.argv=['x']; sys.path.insert(0, r'D:\JT\lora\_work\comfy_panel-h3pose\tools\h3_pose')
import rh_run, h3_pose_workflow as h
T=pathlib.Path(r'D:\CCH3\_jt_test'); PR=pathlib.Path(r'D:\JT\lora\_work\comfy_panel-h3pose\docs\h3-pose\prompts')
v=rh_run.upload(T/'src5s.mp4'); p=rh_run.upload(pathlib.Path(r'D:\CCH3\中式红金刺绣婚纱肖像.png'))
rp=(PR/'六段式_人物替换_样例.txt').read_text(encoding='utf-8')
def body(g): return {'apiKey':rh_run.KEY,'workflowId':h.CARRIER_WORKFLOW_ID,'workflow':json.dumps(g,ensure_ascii=False),'nodeInfoList':[],'addMetadata':False,'usePersonalQueue':False,'instanceType':'default'}
def run(name, g):
    t0=time.time()
    try: task=rh_run._submit('/task/openapi/create',body(g))
    except Exception as e: print(json.dumps({'name':name,'error':str(e)[:900]},ensure_ascii=False),flush=True); return
    res=rh_run.wait(task,every=5)
    print(json.dumps({'name':name,'task':task,'status':res['status'],'points':res['chargedPoint'],'wall_s':round(time.time()-t0),'url':(res['fileUrls'] or [None])[0],'detail':res.get('detail')},ensure_ascii=False),flush=True)
modes=sys.argv_modes if False else ['raw','mask','depth']
ts=[threading.Thread(target=run,args=('E_'+m, h.build_graph('replace','split',v,p,rp,120,seed=42,ref_video=m))) for m in modes]
[t.start() or time.sleep(3) for t in ts]; [t.join() for t in ts]
