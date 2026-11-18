import sys, json, time, pathlib, threading
sys.argv=['x']; sys.path.insert(0, r'D:\JT\lora\_work\comfy_panel-h3pose\tools\h3_pose')
import rh_run, h3_pose_workflow as h
T=pathlib.Path(r'D:\CCH3\_jt_test'); PR=pathlib.Path(r'D:\JT\lora\_work\comfy_panel-h3pose\docs\h3-pose\prompts')
v=rh_run.upload(T/'src5s.mp4'); p=rh_run.upload(pathlib.Path(r'D:\CCH3\中式红金刺绣婚纱肖像.png')); b=rh_run.upload(T/'bg_hall.png')
rp=(PR/'六段式_人物替换_样例.txt').read_text(encoding='utf-8'); tp=(PR/'六段式_动作迁移_带背景图_样例.txt').read_text(encoding='utf-8')
def body(g, kind):
    if kind=='bare': return {'apiKey':rh_run.KEY,'workflow':json.dumps(g),'workflowId':h.CARRIER_WORKFLOW_ID}
    return {'apiKey':rh_run.KEY,'workflowId':h.CARRIER_WORKFLOW_ID,'workflow':json.dumps(g,ensure_ascii=False),'nodeInfoList':[],'addMetadata':False,'usePersonalQueue':False,'instanceType':'default'}
def run(name, g, kind):
    t0=time.time(); task=rh_run._submit('/task/openapi/create',body(g,kind)); fr=None
    while True:
        st=rh_run.status(task)
        if st=='RUNNING' and fr is None: fr=time.time()
        if st in('SUCCESS','FAILED'): break
        time.sleep(4)
    res=rh_run.wait(task,every=4)
    print(json.dumps({'name':name,'task':task,'status':st,'points':res['chargedPoint'],'wall_s':round(time.time()-t0),'queued_s':round((fr or time.time())-t0),'url':(res['fileUrls'] or [None])[0],'detail':res.get('detail')},ensure_ascii=False),flush=True)
g_raw=h.build_graph('replace','split',v,p,rp,120,seed=42)
run('A_bare_raw', g_raw, 'bare')
run('B_server_raw', g_raw, 'server')
g_blur=h.build_graph('replace','split',v,p,rp,120,seed=42,ref_video='blur')
g_pose=h.build_graph('transfer','split',v,p,tp,120,seed=42,background=b,ref_video='pose')
ts=[threading.Thread(target=run,args=('C_replace_blur',g_blur,'server')),threading.Thread(target=run,args=('D_transfer_pose',g_pose,'server'))]
[t.start() for t in ts]; [t.join() for t in ts]
