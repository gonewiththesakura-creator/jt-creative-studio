import http.client
import http.server
import importlib.util
import io
import json
import struct
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _load_server():
    spec = importlib.util.spec_from_file_location("gpu_video_test_server", ROOT / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (64, 96), (180, 140, 120)).save(buf, format="PNG")
    return buf.getvalue()


def _mp4_bytes():
    # Minimal valid-header MP4 with no AV1/prohibited codecs for upload validation
    def box(tag, payload=b""):
        return struct.pack(">I4s", 8 + len(payload), tag) + payload
    ftyp = box(b"ftyp", b"isom\x00\x00\x02\x00isommp41")
    mdat = box(b"mdat", b"0123456789abcdef" * 8)
    return ftyp + mdat


def test_gpu_video_upload_and_backend_isolation(tmp_path, monkeypatch):
    m = _load_server()
    monkeypatch.setattr(m, "DATA_DIR", tmp_path)
    monkeypatch.setattr(m, "JOBS_DIR", tmp_path / "jobs")
    (tmp_path / "jobs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")
    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "_upload_capabilities", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "save_upload_capabilities", lambda: None)

    calls = []
    monkeypatch.setattr(
        m,
        "comfy_upload_temp_file",
        lambda path, fname, ctype, comfy_url=None: (calls.append(("comfy", fname, comfy_url)), f"jt_{fname}")[1],
    )
    monkeypatch.setattr(
        m,
        "rh_upload_temp_file",
        lambda path, fname, ctype: (calls.append(("rh", fname)), f"openapi/{fname}")[1],
    )

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cookie = "jt_session=" + m._encode_session_cookie("gpu-video-upload-session-123456")

    def req(method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        hdrs = {"Cookie": cookie, **(headers or {})}
        raw = b""
        if isinstance(body, (dict, list)):
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, (bytes, bytearray)):
            raw = bytes(body)
        if body is not None:
            hdrs["Content-Length"] = str(len(raw))
        conn.request(method, path, raw if body is not None else None, hdrs)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, json.loads(data)

    try:
        # Non-h3_pose workflow cannot use backend=gpu on /api/upload-start
        st, d = req("POST", "/api/upload-start", {
            "workflow": "h3_t2v_i2v", "input_key": "first_frame", "filename": "a.png", "size": 100, "backend": "gpu",
        })
        assert st == 400, d

        # Chunked upload on h3_pose with backend=gpu routes to comfy_upload_temp_file
        png = _png_bytes()
        st, d = req("POST", "/api/upload-start", {
            "workflow": "h3_pose", "input_key": "person_image", "filename": "person.png", "size": len(png), "backend": "gpu",
        })
        assert st == 200, d
        uid = d["upload_id"]
        st, d = req("POST", f"/api/upload-chunk?id={uid}&offset=0", png, {"Content-Type": "application/octet-stream"})
        assert st == 200 and d["offset"] == len(png)
        deadline = time.time() + 5
        while True:
            st, d = req("POST", "/api/upload-finish", {"upload_id": uid})
            assert st == 200, d
            if "uploadToken" in d:
                break
            assert d.get("status") == "processing" and time.time() < deadline, d
            time.sleep(0.05)
        assert d["uploadToken"].startswith("upl_")
        gpu_person_token = d["uploadToken"]
        assert calls[-1] == ("comfy", "person.png", "http://127.0.0.1:28198")

        # Direct octet-stream /api/upload with backend=gpu also routes to comfy_upload_temp_file
        mp4 = _mp4_bytes()
        st, d = req(
            "POST",
            "/api/upload?workflow=h3_pose&input_key=source_video&filename=src.mp4&backend=gpu",
            mp4,
            {"Content-Type": "application/octet-stream"},
        )
        assert st == 200 and d["uploadToken"].startswith("upl_")
        gpu_video_token = d["uploadToken"]
        assert calls[-1] == ("comfy", "src.mp4", "http://127.0.0.1:28198")

        # Uploading a cloud token vs gpu token must fail cross-backend check
        st, d = req(
            "POST",
            "/api/upload?workflow=h3_pose&input_key=source_video&filename=src.mp4&backend=cloud",
            mp4,
            {"Content-Type": "application/octet-stream"},
        )
        assert st == 200
        cloud_video_token = d["uploadToken"]

        # Cloud token rejected on gpu generate
        st, d = req("POST", "/api/video-generate", {
            "workflow": "h3_pose",
            "generation_backend": "gpu",
            "prompt": "",
            "media": {"source_video": cloud_video_token, "person_image": gpu_person_token},
            "params": {"keep_background": True, "mode": "single", "duration": 2.0, "width": 512, "height": 896, "seed": 42, "control_strength": 0.8},
            "client_request_id": "mismatch-cloud-on-gpu",
        })
        assert st == 400 and "通道" in d["error"]

        # GPU token rejected on cloud generate
        st, d = req("POST", "/api/video-generate", {
            "workflow": "h3_pose",
            "generation_backend": "cloud",
            "prompt": "",
            "media": {"source_video": gpu_video_token, "person_image": gpu_person_token},
            "params": {"keep_background": True, "mode": "single", "duration": 2.0, "width": 512, "height": 896, "seed": 42, "control_strength": 0.8},
            "client_request_id": "mismatch-gpu-on-cloud",
        })
        assert st == 400 and "通道" in d["error"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_gpu_h3_pose_end_to_end_and_range_playback(tmp_path, monkeypatch):
    m = _load_server()
    monkeypatch.setattr(m, "DATA_DIR", tmp_path)
    monkeypatch.setattr(m, "JOBS_DIR", tmp_path / "jobs")
    (tmp_path / "jobs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "_upload_capabilities", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "save_upload_capabilities", lambda: None)

    submitted = []
    fake_mp4 = _mp4_bytes() + b"TAIL_BYTES_FOR_RANGE"

    class FakeComfy(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            pid = f"comfy-pid-{len(submitted) + 1}"
            submitted.append((pid, body["prompt"]))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"prompt_id": pid}).encode())

        def do_GET(self):
            u = urlparse(self.path)
            if u.path.startswith("/history/"):
                pid = u.path.split("/history/", 1)[1]
                if pid == "comfy-pid-1":
                    payload = {pid: {"status": {"status_str": "success", "completed": True}, "outputs": {
                        "50": {"text": ["人物：黑发女生穿白T恤。\n场景：明亮室内。\n镜头：中景正面跳舞。"]},
                        "51": {"text": ["蓝衣少女，双马尾，百褶裙，白色短袜和黑皮鞋。"]},
                    }}}
                else:
                    payload = {pid: {"status": {"status_str": "success", "completed": True}, "outputs": {
                        "91": {"images": [{"filename": "JT_H3_Pose_replace_00001_.mp4", "subfolder": "", "type": "output", "metadata": {"kind": "video"}}]},
                    }}}
                raw = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if u.path == "/view":
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(fake_mp4)))
                self.end_headers()
                self.wfile.write(fake_mp4)
                return
            self.send_response(404)
            self.end_headers()

    comfy_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeComfy)
    comfy_port = comfy_srv.server_address[1]
    threading.Thread(target=comfy_srv.serve_forever, daemon=True).start()

    panel_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    panel_port = panel_srv.server_address[1]
    threading.Thread(target=panel_srv.serve_forever, daemon=True).start()

    session_id = "gpu-video-e2e-session-abcdef"
    cookie = "jt_session=" + m._encode_session_cookie(session_id)
    vid_tok = m.issue_upload_capability("src.mp4", "h3_pose", "source_video", "video", "src.mp4", session_id, backend="gpu")
    img_tok = m.issue_upload_capability("person.png", "h3_pose", "person_image", "image", "person.png", session_id, backend="gpu")

    def req(method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", panel_port, timeout=10)
        hdrs = {"Cookie": cookie, **(headers or {})}
        raw = json.dumps(body).encode("utf-8") if body is not None else None
        if raw is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(raw))
        conn.request(method, path, raw, hdrs)
        resp = conn.getresponse()
        data = resp.read()
        resp_headers = dict(resp.getheaders())
        conn.close()
        return resp.status, resp_headers, data

    try:
        # Unconfigured GPU_COMFY_URL -> 503
        monkeypatch.setattr(m, "GPU_COMFY_URL", "")
        st, _, data = req("POST", "/api/video-generate", {
            "workflow": "h3_pose", "generation_backend": "gpu", "prompt": "",
            "media": {"source_video": vid_tok, "person_image": img_tok},
            "params": {"keep_background": True, "mode": "single", "duration": 2.0, "width": 512, "height": 896, "seed": 42, "control_strength": 0.8},
            "client_request_id": "gpu-video-503",
        })
        assert st == 503

        # Non-h3_pose -> 400
        monkeypatch.setattr(m, "GPU_COMFY_URL", f"http://127.0.0.1:{comfy_port}")
        st, _, data = req("POST", "/api/video-generate", {
            "workflow": "h3_t2v_i2v", "generation_backend": "gpu", "prompt": "test",
            "media": {}, "params": {"width": 512, "height": 512, "duration": 5},
            "client_request_id": "gpu-video-bad-wf",
        })
        assert st == 400

        # Valid gpu h3_pose submit
        st, _, data = req("POST", "/api/video-generate", {
            "workflow": "h3_pose", "generation_backend": "gpu", "prompt": "",
            "media": {"source_video": vid_tok, "person_image": img_tok},
            "params": {"keep_background": True, "mode": "single", "duration": 2.0, "width": 512, "height": 896, "seed": 42, "control_strength": 0.8},
            "client_request_id": "gpu-video-ok-1",
        })
        assert st == 200, data
        res = json.loads(data)
        jid = res["job_id"]

        deadline = time.time() + 10
        while time.time() < deadline and m._jobs[jid]["status"] == "running":
            time.sleep(0.05)

        job = m._jobs[jid]
        assert job["status"] == "done", job
        assert job["provider_status"] == "GPU_DONE"
        assert job["generation_backend"] == "gpu"
        assert job["video_queued"] is False
        assert m._video_waiting() == []
        assert len(submitted) == 2

        # Verify describe graph adaptations for ComfyUI 8b0f1071
        desc_graph = submitted[0][1]
        assert desc_graph["21"]["inputs"]["resolution_steps"] == 1
        assert desc_graph["50"]["class_type"] == "ShowText|pysssss"
        assert desc_graph["51"]["class_type"] == "ShowText|pysssss"

        # Verify composed 6-section prompt & MiniMaxH3FunControlNetApply inputs
        vid_graph = submitted[1][1]
        assert "<Subject 1>" in vid_graph["104"]["inputs"]["prompt"]
        assert "蓝衣少女" in vid_graph["104"]["inputs"]["prompt"]
        assert vid_graph["103"]["inputs"]["start_percent"] == 0.0
        assert vid_graph["103"]["inputs"]["end_percent"] == m.h3_pose_workflow.CONTROL_END

        # Queue snapshot shows gpu job & zero cloud running slots used
        st, _, qraw = req("GET", "/api/video-queue")
        assert st == 200
        q = json.loads(qraw)
        assert q["running"] == 0
        row = next(r for r in q["jobs"] if r["id"] == jid)
        assert row["generation_backend"] == "gpu"

        # Playback endpoint serves video/mp4 + Range 206 support
        media_url = job["images"][0]["url"]
        st, hdrs, full_bytes = req("GET", media_url)
        assert st == 200
        assert hdrs.get("Content-Type") == "video/mp4"
        assert full_bytes == fake_mp4

        st, hdrs, part = req("GET", media_url, headers={"Range": "bytes=0-9"})
        assert st == 206
        assert hdrs.get("Content-Type") == "video/mp4"
        assert hdrs.get("Content-Range") == f"bytes 0-9/{len(fake_mp4)}"
        assert part == fake_mp4[:10]
    finally:
        panel_srv.shutdown()
        panel_srv.server_close()
        comfy_srv.shutdown()
        comfy_srv.server_close()


def test_video_page_contains_gpu_channel_switch():
    html = (ROOT / "static" / "video.html").read_text(encoding="utf-8")
    assert "video-backend-switch" in html
    assert "⚡ 云实例" in html
    assert "⚡ 云实例（免积分）" in html
    assert "generation_backend:videoBackendOf(workflow,state)" in html
    assert "backend=query.get('backend')" in html


def test_gpu_video_fifo_queue_cancel_and_creator_sharing(tmp_path, monkeypatch):
    m = _load_server()
    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")
    started = []
    interrupts = []
    monkeypatch.setattr(m, "run_job", lambda job: started.append(job["id"]))
    monkeypatch.setattr(m, "_interrupt_gpu_comfy", lambda job: interrupts.append(job["id"]))

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    session_id = "gpu-video-queue-session-abcdef"
    cookie = "jt_session=" + m._encode_session_cookie(session_id)
    vid_tok = m.issue_upload_capability("src.mp4", "h3_pose", "source_video", "video", "src.mp4", session_id, backend="gpu")
    img_tok = m.issue_upload_capability("person.png", "h3_pose", "person_image", "image", "person.png", session_id, backend="gpu")

    def req(method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        hdrs = {"Cookie": cookie}
        raw = json.dumps(body).encode("utf-8") if body is not None else None
        if raw is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(raw))
        conn.request(method, path, raw, hdrs)
        resp = conn.getresponse()
        data = json.loads(resp.read())
        conn.close()
        return resp.status, data

    payload = {
        "workflow": "h3_pose", "generation_backend": "gpu", "prompt": "",
        "media": {"source_video": vid_tok, "person_image": img_tok},
        "params": {"keep_background": True, "mode": "single", "duration": 2.0, "width": 512, "height": 896, "seed": 42, "control_strength": 0.8},
    }
    try:
        st1, d1 = req("POST", "/api/video-generate", {**payload, "client_request_id": "gv-1"})
        assert st1 == 200 and d1["status"] == "running"

        # 2nd video GPU job queues instead of 429
        st2, d2 = req("POST", "/api/video-generate", {**payload, "client_request_id": "gv-2"})
        assert st2 == 200 and d2["status"] == "queued" and d2["generation_backend"] == "gpu" and d2["queue_position"] == 1

        # 3rd creator GPU job joins the shared GPU FIFO queue at position 2
        st3, d3 = req("POST", "/api/generate", {
            "workflow": "anima02", "prompt": "1girl", "width": 768, "height": 1024,
            "batch": 1, "style_id": "original_sketch", "mode": "original",
            "generation_backend": "gpu", "client_request_id": "gv-creator-3",
        })
        assert st3 == 200 and d3["status"] == "queued" and d3["queue_position"] == 2

        st_q, q = req("GET", "/api/video-queue")
        assert st_q == 200 and q["running"] == 0 and q["gpu_running"] == 1 and q["gpu_waiting"] == 2
        row1 = next(r for r in q["jobs"] if r["id"] == d1["job_id"])
        row2 = next(r for r in q["jobs"] if r["id"] == d2["job_id"])
        assert row1["cancellable"] is True
        assert row2["position"] == 1 and row2["editable"] is True

        # Cancel running video GPU job -> dispatches queued #2
        st_cr, _ = req("POST", "/api/video-queue", {"job_id": d1["job_id"], "revision": 0, "action": "cancel_running"})
        assert st_cr == 200
        assert m._jobs[d1["job_id"]]["status"] == "cancelled"
        deadline = time.time() + 3
        while time.time() < deadline and d2["job_id"] not in started:
            time.sleep(0.05)
        assert d1["job_id"] in interrupts
        assert d2["job_id"] in started
    finally:
        srv.shutdown()
        srv.server_close()


def test_admin_only_gpu_direct_upload_ticket_and_complete(monkeypatch):
    from types import SimpleNamespace
    m = _load_server()
    monkeypatch.setattr(m, "GPU_DIRECT_UPLOAD_URL", "https://gpu-direct.example.test")
    current_user = {"is_admin": False}

    session_id = "gpu-direct-upload-session-abcdef"
    monkeypatch.setattr(m._membership, "enabled", True)
    monkeypatch.setattr(m._membership, "guard", lambda handler, path, write=False: False)
    monkeypatch.setattr(m._membership, "session", lambda handler: {"user": dict(current_user)})
    monkeypatch.setattr(m._membership, "owner_key", lambda handler: session_id)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cookie = "jt_session=" + m._encode_session_cookie(session_id)

    def req(method, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        raw = json.dumps(body).encode("utf-8")
        hdrs = {"Cookie": cookie, "Content-Type": "application/json", "Content-Length": str(len(raw))}
        conn.request(method, path, raw, hdrs)
        resp = conn.getresponse()
        data = json.loads(resp.read())
        conn.close()
        return resp.status, data

    try:
        # Non-admin gets 403
        st_na, _ = req("POST", "/api/gpu-direct-upload-ticket", {
            "workflow": "h3_pose", "input_key": "source_video", "filename": "clip.mp4", "size": 1024,
        })
        assert st_na == 403
        st_na2, _ = req("POST", "/api/gpu-direct-upload-complete", {
            "workflow": "h3_pose", "input_key": "source_video", "filename": "clip.mp4", "remote_name": "jt_direct_1.mp4",
        })
        assert st_na2 == 403

        # Admin gets direct upload ticket and token
        current_user["is_admin"] = True
        st_t, ticket = req("POST", "/api/gpu-direct-upload-ticket", {
            "workflow": "h3_pose", "input_key": "source_video", "filename": "clip.mp4", "size": 1024,
        })
        assert st_t == 200
        assert ticket["upload_url"] == "https://gpu-direct.example.test/upload/image"
        assert ticket["upload_name"].startswith("jt_direct_") and ticket["upload_name"].endswith(".mp4")

        # Reject path traversal on complete
        st_bad, _ = req("POST", "/api/gpu-direct-upload-complete", {
            "workflow": "h3_pose", "input_key": "source_video", "filename": "clip.mp4", "remote_name": "../etc/passwd",
        })
        assert st_bad == 400

        st_c, comp = req("POST", "/api/gpu-direct-upload-complete", {
            "workflow": "h3_pose", "input_key": "source_video", "filename": "clip.mp4", "remote_name": ticket["upload_name"],
        })
        assert st_c == 200 and comp["direct"] is True and comp["uploadToken"]
        img_tok = m.issue_upload_capability("person.png", "h3_pose", "person_image", "image", "person.png", session_id, backend="gpu")
        pm, _ = m.resolve_upload_capabilities(m.WORKFLOWS["h3_pose"], {"source_video": comp["uploadToken"], "person_image": img_tok}, session_id, {}, expected_backend="gpu")
        assert pm["source_video"] == ticket["upload_name"]

        # Verify built pages include direct upload route
        assert "/api/gpu-direct-upload-ticket" in (ROOT / "static" / "video.html").read_text(encoding="utf-8")
        assert "/api/gpu-direct-upload-ticket" in (ROOT / "static" / "realism.html").read_text(encoding="utf-8")
    finally:
        srv.shutdown()
        srv.server_close()


def test_gpu_h3_split_runs_sequential_segments_and_frees_memory(tmp_path, monkeypatch):
    import h3_pose_workflow as h3
    m = _load_server()
    monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")
    monkeypatch.setattr(m, "_gpu_runtime_config", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)

    job = {
        "id": "h3split01",
        "workflow": "h3_pose",
        "generation_backend": "gpu",
        "prompt": "",
        "h3_prompt": "subject_definitions:\n<Picture 1> test\nsummary:\ntest\nretention_analysis:\ntest\ndetailed_description:\ntest",
        "prompt_ids": [],
        "provider_media": {"source_video": "src.mp4", "person_image": "person.png"},
        "params": {
            "keep_background": True, "mode": "split", "duration": 10.1,
            "width": 640, "height": 1152, "seed": 42, "control_strength": 0.8,
        },
        "progress_pct": 0,
    }
    full_graph_no_sage = m._normalize_gpu_h3_graph(
        m.rh_build_h3_pose_graph(job, m.WORKFLOWS["h3_pose"]), describe=False, use_sage_attention=False
    )
    assert "61" not in full_graph_no_sage
    assert full_graph_no_sage["103"]["inputs"]["model"] == ["6", 0]

    full_graph = m._normalize_gpu_h3_graph(
        m.rh_build_h3_pose_graph(job, m.WORKFLOWS["h3_pose"]), describe=False, use_sage_attention=True
    )
    assert full_graph["61"]["class_type"] == "MiniMaxH3MemoryEfficientSageAttentionPatch"
    assert full_graph["61"]["inputs"]["model"] == ["6", 0]
    assert full_graph["103"]["inputs"]["model"] == ["61", 0]
    assert full_graph["203"]["inputs"]["model"] == ["61", 0]

    segs = m._split_gpu_h3_segment_graphs(full_graph)
    assert len(segs) == 2
    assert "61" in segs[0] and "61" in segs[1]
    assert "10" not in segs[0] and "200" not in segs[0] and "211" not in segs[0]
    assert segs[0]["90"]["inputs"]["images"] == ["110", 0] and segs[0]["90"]["inputs"]["audio"] == ["100", 2]
    assert "10" not in segs[1] and "100" not in segs[1] and "211" not in segs[1]
    assert segs[1]["90"]["inputs"]["images"] == ["210", 0] and segs[1]["90"]["inputs"]["audio"] == ["200", 2]

    calls = []
    submitted_graphs = []
    concat_calls = []

    monkeypatch.setattr(m, "_free_gpu_comfy_memory", lambda url: calls.append(("free", url)))
    monkeypatch.setattr(m, "_gpu_has_node", lambda url, cls: cls == "MiniMaxH3MemoryEfficientSageAttentionPatch")
    monkeypatch.setattr(m, "gpu_prepare_h3_prompt", lambda j, w, url: j.update({"h3_prompt": "subject_definitions:\n<Picture 1> test\nsummary:\ntest\nretention_analysis:\ntest\ndetailed_description:\ntest"}))

    def fake_submit(payload, comfy_url=None):
        pid = f"pid-{len(submitted_graphs) + 1}"
        submitted_graphs.append(payload["prompt"])
        calls.append(("submit", pid))
        return pid

    def fake_wait(j, pid, comfy_url, **kw):
        calls.append(("wait", pid))
        return {"91": {"videos": [{"filename": f"{pid}.mp4", "subfolder": "", "type": "output"}]}}

    monkeypatch.setattr(m, "submit_job", fake_submit)
    monkeypatch.setattr(m, "_comfy_wait_history", fake_wait)
    monkeypatch.setattr(m, "http_bytes", lambda url, timeout=300: b"FAKE_MP4_" + url.encode())

    def fake_concat(seg_paths, dest_path):
        concat_calls.append((list(seg_paths), dest_path))
        Path(dest_path).write_bytes(b"STITCHED_MP4")

    monkeypatch.setattr(m, "_concat_mp4_segments", fake_concat)

    jobdir = tmp_path / "h3split01"
    imgs = m.gpu_run_h3_pose(job, jobdir, m.WORKFLOWS["h3_pose"])

    assert len(submitted_graphs) == 2
    assert len(concat_calls) == 1 and len(concat_calls[0][0]) == 2
    assert calls.count(("free", "http://127.0.0.1:28198")) == 4  # pre-describe, post-describe, post-seg1, post-seg2
    assert imgs[0]["file"] == "JT_H3_pose_split_h3split01.mp4"
    assert imgs[0]["size"] == len(b"STITCHED_MP4")
    assert job["progress_pct"] == 100
