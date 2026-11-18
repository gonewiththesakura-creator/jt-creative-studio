#!/usr/bin/env python
"""Paid end-to-end check through server.py's own RunningHub path (upload -> submit -> poll -> billing).

Imports server.py with a throwaway PANEL_DIR, so no production ledger is touched.
  python tools/h3_pose/server_e2e.py realcomic <image>
  python tools/h3_pose/server_e2e.py h3_pose_replace  <video> <person> <prompt.txt> [mode] [duration]
  python tools/h3_pose/server_e2e.py h3_pose_transfer <video> <person> <prompt.txt> [mode] [duration] [bg]
"""
import json
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
LOCAL_KEY_FILE = pathlib.Path(r"D:\JT\JT工作台\私密\RunningHub\RUNNINGHUB_API_KEY.txt")
if not os.environ.get("RUNNINGHUB_API_KEY_FILE") and LOCAL_KEY_FILE.is_file():
    os.environ["RUNNINGHUB_API_KEY_FILE"] = str(LOCAL_KEY_FILE)
os.environ["PANEL_DIR"] = tempfile.mkdtemp(prefix="jt_rh_e2e_")
os.environ.setdefault("COMFY_URL", "http://127.0.0.1:9")
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
sys.stdout.reconfigure(encoding="utf-8")
import server  # noqa: E402


def upload(path, kind):
    path = pathlib.Path(path)
    ctype = {"image": "image/png", "video": "video/mp4"}[kind]
    return server.rh_upload_temp_file(path, path.name, ctype)


def main():
    wid = sys.argv[1]
    w = server.get_workflow(wid) if hasattr(server, "get_workflow") else None
    if not w:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        w = next(x for x in cfg["workflows"] if x["id"] == wid)
    job = {"id": "e2e-" + wid + "-" + str(int(time.time())), "workflow": wid, "params": {}, "provider_media": {}}
    started = time.time()
    if wid == "realcomic":
        job["provider_media"] = {"source_image": upload(sys.argv[2], "image")}
        job["params"] = {"requirements": ""}
        images = server.rh_run_ai_app(job, w)
    else:
        video, person, prompt = sys.argv[2:5]
        mode = sys.argv[5] if len(sys.argv) > 5 else "split"
        duration = float(sys.argv[6]) if len(sys.argv) > 6 else 5.0
        media = {"source_video": upload(video, "video"), "person_image": upload(person, "image")}
        if len(sys.argv) > 7:
            media["background_image"] = upload(sys.argv[7], "image")
        job["provider_media"] = media
        job["params"] = {"prompt": pathlib.Path(prompt).read_text(encoding="utf-8"), "mode": mode,
                         "duration": duration, "seed": 42}
        images = server.rh_run_h3_pose(job, w)
    details = server.rh_output_details(job["rh_task_id"])
    points = sum(float(r.get("chargedPoint") or 0) for r in details if isinstance(r, dict))
    print(json.dumps({"workflow": wid, "taskId": job["rh_task_id"], "seconds": round(time.time() - started),
                      "results": images, "billing": server.public_rh_billing(job) if hasattr(server, "public_rh_billing") else None,
                      "chargedPoint": round(points, 2), "fileUrls": [r.get("fileUrl") for r in details]},
                     ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
