#!/usr/bin/env python
"""RunningHub (runninghub.ai) command-line client + H3 pose workflows.

Key: RUNNINGHUB_API_KEY_FILE, else RUNNINGHUB_API_KEY; locally defaults to JT工作台/私密/RunningHub/RUNNINGHUB_API_KEY.txt.

  python tools/h3_pose/rh_run.py balance
  python tools/h3_pose/rh_run.py h3 --task replace --mode split --video v.mp4 --person p.png \
         --prompt docs/h3-pose/prompts/六段式_人物替换_样例.txt [--bg bg.png] [--seed 42 --w 640 --h 1152]
  python tools/h3_pose/rh_run.py app --webapp 2115115811690397698 --nodes nodes.json   # nodeInfoList; fieldValue "@file.png" uploads
  python tools/h3_pose/rh_run.py wait <taskId>

Prints JSON with taskId, status, fileUrl list and chargedPoint. Max 3 concurrent tasks (code 421 = queue full,
retried); status polling tolerates transient SSL/network errors. A submit is never blindly re-sent after
an ambiguous transport failure (that could bill twice).
"""
import argparse
import json
import os
import pathlib
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import h3_pose_workflow  # noqa: E402

LOCAL_KEY_FILE = pathlib.Path(r"D:\JT\JT工作台\私密\RunningHub\RUNNINGHUB_API_KEY.txt")
if not os.environ.get("RUNNINGHUB_API_KEY_FILE") and LOCAL_KEY_FILE.is_file():
    os.environ["RUNNINGHUB_API_KEY_FILE"] = str(LOCAL_KEY_FILE)

HOST = "https://www.runninghub.ai"
KEY = h3_pose_workflow.load_rh_key()


def _post(path, body=None, data=None, headers=None, timeout=60):
    hdr = {"Authorization": "Bearer " + KEY}
    if data is None:
        data = json.dumps(body or {}).encode()
        hdr["Content-Type"] = "application/json"
    hdr.update(headers or {})
    req = urllib.request.Request(HOST + path, data=data, headers=hdr, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode() or "{}")


def _post_retry(path, body, tries=6):
    """For idempotent reads only (status/outputs/balance)."""
    for i in range(tries):
        try:
            return _post(path, body)
        except (ssl.SSLError, urllib.error.URLError, ConnectionError, TimeoutError) as e:
            if i == tries - 1:
                raise
            print(f"[retry] {path}: {e}", file=sys.stderr)
            time.sleep(3 + 3 * i)


def upload(path):
    path = pathlib.Path(path)
    boundary = "----rh" + uuid.uuid4().hex
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode()
    data = head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    r = _post("/openapi/v2/media/upload/binary", data=data, timeout=600,
              headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    name = (r.get("data") or {}).get("fileName")
    if r.get("code") not in (0, 200) or not name:
        raise RuntimeError(f"upload failed: {r.get('code')} {r.get('msg') or r.get('message')}")
    return name


def _submit(path, body):
    while True:
        r = _post(path, body, timeout=120)
        if r.get("code") == 421:  # queue full (3 concurrent): nothing was created, safe to retry
            print("[queue full] waiting 30s", file=sys.stderr)
            time.sleep(30)
            continue
        task = (r.get("data") or {}).get("taskId")
        if r.get("code") == 0 and task:
            return str(task)
        raise RuntimeError("submit rejected: " + json.dumps(r, ensure_ascii=False)[:800])


def run_app(webapp_id, node_info_list):
    return _submit("/task/openapi/ai-app/run", {"webappId": str(webapp_id), "apiKey": KEY,
                                                 "nodeInfoList": node_info_list})


def run_graph(graph, workflow_id=h3_pose_workflow.CARRIER_WORKFLOW_ID):
    return _submit("/task/openapi/create", {"apiKey": KEY, "workflowId": str(workflow_id),
                                             "workflow": json.dumps(graph, ensure_ascii=False)})


def status(task):
    return (_post_retry("/task/openapi/status", {"apiKey": KEY, "taskId": task}) or {}).get("data")


def outputs(task):
    return _post_retry("/task/openapi/outputs", {"apiKey": KEY, "taskId": task})


def cancel(task):
    return _post("/task/openapi/cancel", {"apiKey": KEY, "taskId": task})


def balance():
    return (_post_retry("/uc/openapi/accountStatus", {"apikey": KEY}) or {}).get("data")


def wait(task, timeout=3600, every=15):
    end = time.time() + timeout
    while time.time() < end:
        st = status(task)
        if st in ("SUCCESS", "FAILED"):
            out = outputs(task)
            rows = out.get("data") if isinstance(out.get("data"), list) else []
            points = sum(float(r.get("chargedPoint") or 0) for r in rows if isinstance(r, dict))
            res = {"taskId": task, "status": st, "fileUrls": [r.get("fileUrl") for r in rows if isinstance(r, dict)],
                   "chargedPoint": round(points, 2)}
            if st == "FAILED":
                res["detail"] = json.dumps(out.get("data"), ensure_ascii=False)[:800]
            return res
        print(f"[{time.strftime('%H:%M:%S')}] {task} {st}", file=sys.stderr)
        time.sleep(every)
    return {"taskId": task, "status": "TIMEOUT"}


def probe_frames(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(video)], capture_output=True, text=True).stdout
    return round(float(out) * h3_pose_workflow.FPS)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("balance")
    w = sub.add_parser("wait"); w.add_argument("task")
    a = sub.add_parser("app"); a.add_argument("--webapp", required=True); a.add_argument("--nodes", required=True)
    a.add_argument("--no-wait", action="store_true")
    h = sub.add_parser("h3")
    h.add_argument("--task", choices=["replace", "transfer"], required=True)
    h.add_argument("--mode", choices=["single", "split"], default="split")
    h.add_argument("--video", required=True); h.add_argument("--person", required=True); h.add_argument("--bg")
    h.add_argument("--prompt", action="append", required=True, help="six-section prompt file; repeat once per split segment")
    h.add_argument("--w", type=int, default=640); h.add_argument("--h", type=int, default=1152)
    h.add_argument("--seed", type=int, default=42); h.add_argument("--cstr", type=float, default=0.8)
    h.add_argument("--dry", help="write the graph JSON here and stop"); h.add_argument("--no-wait", action="store_true")
    args = ap.parse_args()
    if not KEY:
        sys.exit("set RUNNINGHUB_API_KEY or RUNNINGHUB_API_KEY_FILE")
    if args.cmd == "balance":
        print(json.dumps(balance(), ensure_ascii=False)); return
    if args.cmd == "wait":
        print(json.dumps(wait(args.task), ensure_ascii=False)); return
    if args.cmd == "app":
        nodes = json.loads(pathlib.Path(args.nodes).read_text(encoding="utf-8"))
        for n in nodes:
            v = n.get("fieldValue")
            if isinstance(v, str) and v.startswith("@"):
                n["fieldValue"] = upload(v[1:])
        task = run_app(args.webapp, nodes)
    else:
        prompts = [pathlib.Path(p).read_text(encoding="utf-8") for p in args.prompt]
        frames = probe_frames(args.video)
        names = ("video.mp4", "person.png", "bg.png") if args.dry else (
            upload(args.video), upload(args.person), upload(args.bg) if args.bg else None)
        graph = h3_pose_workflow.build_graph(args.task, args.mode, names[0], names[1], prompts, frames,
                                             background=names[2] if args.bg else None, width=args.w,
                                             height=args.h, seed=args.seed, control_strength=args.cstr)
        if args.dry:
            pathlib.Path(args.dry).write_text(json.dumps(graph, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"frames={frames} segments={h3_pose_workflow.plan_segments(frames, args.mode)} -> {args.dry}")
            return
        task = run_graph(graph)
    print(json.dumps({"taskId": task}), flush=True)
    if not args.no_wait:
        print(json.dumps(wait(task), ensure_ascii=False))


if __name__ == "__main__":
    main()
