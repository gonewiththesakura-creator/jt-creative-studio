"""关键点动作评分: python pose_score.py 源 成片1 成片2 ...  (mediapipe, 比较关节角度, 不受衣服/取景影响)"""
import sys,subprocess,numpy as np,cv2,mediapipe as mp
sys.stdout.reconfigure(encoding="utf-8")
P=mp.solutions.pose
def kp(path):
    cap=cv2.VideoCapture(path);fps=cap.get(5);out=[];i=0
    pose=P.Pose(static_image_mode=False,model_complexity=2,smooth_landmarks=False)
    step=fps/24.0;nxt=0.0
    while True:
        ok,f=cap.read()
        if not ok:break
        if i>=nxt:
            nxt+=step;r=pose.process(cv2.cvtColor(f,cv2.COLOR_BGR2RGB))
            out.append(np.array([[l.x*f.shape[1],l.y*f.shape[0],l.visibility] for l in r.pose_landmarks.landmark]) if r.pose_landmarks else None)
        i+=1
    return out
def ang(a,b,c):
    u=a-b;v=c-b;return np.degrees(np.arccos(np.clip((u*v).sum()/(np.linalg.norm(u)*np.linalg.norm(v)+1e-9),-1,1)))
J={"L肘":(11,13,15),"R肘":(12,14,16),"L肩":(23,11,13),"R肩":(24,12,14),"L髋":(11,23,25),"R髋":(12,24,26),"L膝":(23,25,27),"R膝":(24,26,28)}
def series(K):
    S=np.full((len(K),len(J)),np.nan)
    for t,k in enumerate(K):
        if k is None:continue
        for j,(a,b,c) in enumerate(J.values()):
            if min(k[a,2],k[b,2],k[c,2])>0.5:S[t,j]=ang(k[a,:2],k[b,:2],k[c,:2])
    return S
A=series(kp(sys.argv[1]));print("源帧",len(A))
for p in sys.argv[2:]:
    B=series(kp(p));n=min(len(A),len(B));a,b=A[:n],B[:n];d=np.abs(a-b);m=~np.isnan(d)
    cs=[np.corrcoef(a[mm,j],b[mm,j])[0,1] for j in range(len(J)) if (mm:=m[:,j]).sum()>20]
    print(f"{p.split('/')[-1]:18s} 有效比例 {m.mean():.2f}  平均角度差 {np.nanmean(d):.1f}°  中位 {np.nanmedian(d):.1f}°  逐关节相关均值 {np.mean(cs):.3f}")
