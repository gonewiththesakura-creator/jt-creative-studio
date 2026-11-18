import numpy as np, subprocess, sys
def frames(p,w=96,h=128):
    r=subprocess.run(["ffmpeg","-loglevel","error","-i",p,"-vf",f"fps=24,scale={w}:{h},format=gray","-f","rawvideo","-"],capture_output=True).stdout
    return np.frombuffer(r,np.uint8).reshape(-1,h,w).astype(np.float32)
def blur(a):
    k=np.ones(5)/5
    return a
S=frames(sys.argv[1]); print("src frames",len(S))
def mot(F): return np.array([np.abs(F[i+1]-F[i]).mean() for i in range(len(F)-1)])
ms=mot(S)
def ncc(a,b):
    a=a-a.mean(); b=b-b.mean(); return float((a*b).sum()/np.sqrt((a*a).sum()*(b*b).sum()+1e-9))
for name in sys.argv[2:]:
    F=frames(name); m=mot(F); n=min(len(ms),len(m))
    best=max(((ncc(ms[max(0,-l):n-max(0,l)] if False else ms[:n-abs(l)] if l>=0 else ms[-l:n], m[l:n] if l>=0 else m[:n+l]),l) for l in range(-6,7)),key=lambda x:x[0])
    # spatial: edge-map correlation to source frame-aligned (silhouette/pose proxy)
    def edges(F): 
        gx=np.abs(np.diff(F,axis=2))[:,:-1,:]; gy=np.abs(np.diff(F,axis=1))[:,:,:-1]; return gx+gy
    E1=edges(S[:n]); E2=edges(F[:n]); sp=np.mean([ncc(E1[i],E2[i]) for i in range(n)])
    print(f"{name.split('/')[-1][:28]:28s} frames={len(F)} motionNCC@lag0={ncc(ms[:n-1],m[:n-1]):.3f} best={best[0]:.3f}@lag{best[1]} edgeNCC={sp:.3f}")
