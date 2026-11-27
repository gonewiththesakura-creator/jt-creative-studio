import http.client
import http.server
import importlib.util
import io
import json
import threading
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _load_server():
    spec = importlib.util.spec_from_file_location("gpu_backend_test_server", ROOT / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_original_styles_picker_no_zero_value_bug():
    layout = (ROOT / "frontend" / "accretion-layout.js").read_text(encoding="utf-8")
    assert "option.value === '0'" not in layout
    assert "noneVal" in layout
    assert "field.noneVal !== null" in layout
    assert "entry.noneVal !== null" in layout
    assert "if (field && field.noneVal !== null) choose(field, field.noneVal);" in layout


def test_normalize_gpu_api_paths():
    m = _load_server()
    api = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "Anima\\anima-base-v1.0.safetensors"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "Anima\\qwen_3_06b_base.safetensors"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "Anima\\qwen_image_vae.safetensors"}},
    }
    norm = m._normalize_gpu_api(api)
    assert norm["1"]["inputs"]["unet_name"] == "Anima/anima-base-v1.0.safetensors"
    assert norm["2"]["inputs"]["clip_name"] == "Anima/qwen_3_06b_base.safetensors"
    assert norm["3"]["inputs"]["vae_name"] == "qwen_image_vae.safetensors"


def test_gpu_backend_submit_and_health(tmp_path, monkeypatch):
    m = _load_server()
    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "run_job", lambda job: None)
    monkeypatch.setattr(m, "GPU_COMFY_URL", "")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cookie = "jt_session=" + m._encode_session_cookie("gpu-backend-test-session-123456")

    def req(method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        headers = {"Cookie": cookie}
        raw = b""
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(raw))
        conn.request(method, path, raw if body is not None else None, headers)
        resp = conn.getresponse()
        data = json.loads(resp.read())
        conn.close()
        return resp.status, data

    try:
        # Unconfigured GPU_COMFY_URL -> 503
        st, data = req("POST", "/api/generate", {
            "workflow": "anima02",
            "prompt": "1girl, solo",
            "width": 768,
            "height": 1024,
            "batch": 1,
            "style_id": "original_sketch",
            "mode": "original",
            "generation_backend": "gpu",
            "client_request_id": "gpu-unconfigured-1",
        })
        assert st == 503

        monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:18198")
        st, data = req("POST", "/api/generate", {
            "workflow": "anima02",
            "prompt": "1girl, solo",
            "width": 768,
            "height": 1024,
            "batch": 1,
            "style_id": "original_graphic",
            "mode": "original",
            "generation_backend": "gpu",
            "client_request_id": "gpu-configured-1",
        })
        assert st == 200, data
        job = m._jobs[data["job_id"]]
        assert job["generation_backend"] == "gpu"
        assert job["style_id"] == "original_graphic"
        assert job["loras"] == {"LORA1": "02_style2_step900.safetensors", "LORA2": "02_style2_step900.safetensors"}

        st, health = req("GET", "/api/health")
        assert st == 200
        assert "gpu_comfy_ok" in health
        assert health["gpu_busy"] is True

        job["status"] = "done"
        st, health = req("GET", "/api/health")
        assert st == 200
        assert health["gpu_busy"] is False
    finally:
        srv.shutdown()
        srv.server_close()


def test_gpu_local_run_image_uses_gpu_url_and_pure_loras(tmp_path, monkeypatch):
    m = _load_server()
    monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")
    monkeypatch.setattr(m, "COMFY_URL", "http://127.0.0.1:18188")

    captured = {}

    def fake_submit(payload, comfy_url=None):
        captured["payload"] = payload
        captured["submit_url"] = comfy_url
        return "pid-gpu-1"

    def fake_wait(job, pid, stage_index, stage_total, timeout=1800, comfy_url=None):
        captured["wait_url"] = comfy_url
        return [{"filename": "gpu_00001_.png", "subfolder": "", "type": "output"}]

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 210, 220)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    def fake_preview(im, dest, comfy_url=None):
        captured["preview_url"] = comfy_url
        p = Path(dest)
        p.write_bytes(png_bytes)
        return p

    monkeypatch.setattr(m, "submit_job", fake_submit)
    monkeypatch.setattr(m, "_wait_progress", fake_wait)
    monkeypatch.setattr(m, "fetch_preview_and_save", fake_preview)

    job = {
        "id": "jobgpu123",
        "workflow": "anima02",
        "generation_backend": "gpu",
        "prompt": "1girl, solo",
        "negative_prompt": "lowres",
        "width": 768,
        "height": 1024,
        "batch": 1,
        "hd": 0,
        "seed": 42,
        "trigger": "jt_style1_v1",
        "loras": {"LORA1": "01_style1_step900.safetensors", "LORA2": "01_style1_step900.safetensors"},
        "lora_strengths": {"LORA1": 0.7, "LORA2": 0.6},
        "prompt_ids": [],
    }
    imgs = m.local_run_image(job, tmp_path, m.WORKFLOWS["anima02"])
    assert len(imgs) == 1
    assert captured["submit_url"] == "http://127.0.0.1:28198"
    assert captured["wait_url"] == "http://127.0.0.1:28198"
    assert captured["preview_url"] == "http://127.0.0.1:28198"
    prompt_graph = captured["payload"]["prompt"]
    assert prompt_graph["1"]["inputs"]["unet_name"] == "Anima/anima-base-v1.0.safetensors"
    assert prompt_graph["2"]["inputs"]["clip_name"] == "Anima/qwen_3_06b_base.safetensors"
    assert prompt_graph["3"]["inputs"]["vae_name"] == "qwen_image_vae.safetensors"
    assert prompt_graph["70"]["inputs"]["lora_name"] == "01_style1_step900.safetensors"
    assert prompt_graph["71"]["inputs"]["lora_name"] == "01_style1_step900.safetensors"


def test_membership_store_allows_gpu_backend_on_legacy_and_new_plans(tmp_path):
    import pytest
    from membership_store import MembershipError, MembershipStore

    assert "gpu" in MembershipStore.BACKENDS
    now = [1800000000]
    store = MembershipStore(tmp_path / "members.sqlite3", clock=lambda: now[0])
    admin = store.upsert_identity("https://identity.example", "admin", "admin")
    admin = store.bootstrap_admin(admin["id"])
    alice = store.upsert_identity("https://identity.example", "alice", "Alice")
    bob = store.upsert_identity("https://identity.example", "bob", "Bob")

    legacy_plan = store.save_plan(admin["id"], {
        "name": "legacy-cloud", "duration_days": 30, "image_units": 5, "video_units": 2,
        "max_concurrent": 2, "features": ["image", "video"], "backends": ["cloud", "api", "local"],
        "price_display": "test",
    })
    code_a = store.issue_codes(admin["id"], legacy_plan["id"])[0]["code"]
    store.redeem(alice["id"], code_a)

    res_img = store.reserve_job(alice["id"], "gpu-img-1", "image", 1, "gpu")
    assert res_img["backend"] == "gpu"
    store.start_job("gpu-img-1")
    store.settle_job("gpu-img-1", True)

    res_vid = store.reserve_job(alice["id"], "gpu-vid-1", "video", 1, "gpu")
    assert res_vid["backend"] == "gpu"

    api_only_plan = store.save_plan(admin["id"], {
        "name": "api-only", "duration_days": 30, "image_units": 5, "video_units": 0,
        "max_concurrent": 2, "features": ["image"], "backends": ["api"],
        "price_display": "test",
    })
    code_b = store.issue_codes(admin["id"], api_only_plan["id"])[0]["code"]
    store.redeem(bob["id"], code_b)

    with pytest.raises(MembershipError) as exc:
        store.reserve_job(bob["id"], "gpu-img-forbidden", "image", 1, "gpu")
    assert exc.value.code == "feature_forbidden" and exc.value.status == 403


def test_sketch_repro_cloud_and_gpu_route(tmp_path, monkeypatch):
    m = _load_server()
    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "run_job", lambda job: None)
    monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cookie = "jt_session=" + m._encode_session_cookie("sketch-repro-session-123456")

    def req(method, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        raw = json.dumps(body).encode("utf-8")
        headers = {
            "Cookie": cookie,
            "Content-Type": "application/json",
            "Content-Length": str(len(raw)),
        }
        conn.request(method, path, raw, headers)
        resp = conn.getresponse()
        data = json.loads(resp.read())
        conn.close()
        return resp.status, data

    exact_prompt = "masterpiece, best quality, highres, very aesthetic,\n\njt_style1_v2,\n\n1girl, solo"
    try:
        for idx, backend in enumerate(("cloud", "gpu")):
            st, data = req("POST", "/api/generate", {
                "workflow": "anima02",
                "prompt": exact_prompt,
                "negative_prompt": "lowres",
                "width": 904,
                "height": 1704,
                "batch": 1,
                "hd": 0,
                "seed_mode": "fixed",
                "seed": 384462909408807,
                "style_id": "sketch_repro",
                "mode": "original",
                "generation_backend": backend,
                "client_request_id": f"sketch-repro-{backend}-{idx}",
            })
            assert st == 200, data
            job = m._jobs[data["job_id"]]
            assert (job["width"], job["height"]) == (904, 1704)
            assert job["trigger"] == ""
            assert job["loras"] == {
                "LORA1": "02_style2_step900.safetensors",
                "LORA2": "02_style2_step900.safetensors",
            }
            assert job["lora_strengths"] == {"LORA1": 0.7, "LORA2": 0.6}

            if backend == "cloud":
                nodes = {
                    (item["nodeId"], item["fieldName"]): item["fieldValue"]
                    for item in m.rh_build_node_info(job)
                }
                assert nodes[("4", "text")] == exact_prompt
                assert nodes[("6", "width")] == 904
                assert nodes[("6", "height")] == 1704
                assert nodes[("7", "lora_name")] == "02_style2_step900.safetensors"
                assert nodes[("8", "lora_name")] == "02_style2_step900.safetensors"
                assert nodes[("7", "strength_model")] == 0.7
                assert nodes[("8", "strength_model")] == 0.6
                assert nodes[("10", "seed")] == 384462909408807
            else:
                captured = {}
                buf = io.BytesIO()
                Image.new("RGB", (64, 64), (240, 240, 240)).save(buf, format="PNG")
                png_bytes = buf.getvalue()

                def fake_submit(payload, comfy_url=None):
                    captured["payload"] = payload
                    return "pid-sketch-repro"

                def fake_wait(j, pid, stage_index, stage_total, timeout=1800, comfy_url=None):
                    return [{"filename": "repro.png", "subfolder": "", "type": "output"}]

                def fake_preview(im, dest, comfy_url=None):
                    p = Path(dest)
                    p.write_bytes(png_bytes)
                    return p

                monkeypatch.setattr(m, "submit_job", fake_submit)
                monkeypatch.setattr(m, "_wait_progress", fake_wait)
                monkeypatch.setattr(m, "fetch_preview_and_save", fake_preview)
                m.local_run_image(job, tmp_path, m.WORKFLOWS["anima02"])
                graph = captured["payload"]["prompt"]
                assert graph["4"]["inputs"]["text"] == exact_prompt
                assert graph["6"]["inputs"]["width"] == 904
                assert graph["6"]["inputs"]["height"] == 1704
                assert graph["70"]["inputs"]["lora_name"] == "02_style2_step900.safetensors"
                assert graph["71"]["inputs"]["lora_name"] == "02_style2_step900.safetensors"
                assert graph["70"]["inputs"]["strength_model"] == 0.7
                assert graph["71"]["inputs"]["strength_model"] == 0.6
                assert graph["9"]["inputs"]["seed"] == 384462909408807
    finally:
        srv.shutdown()
        srv.server_close()


def test_original_and_sketch_repro_runtime_none_option():
    style_data_js = (ROOT / "frontend" / "pages" / "creator" / "style-data.js").read_text(encoding="utf-8")
    promptgen_html = (ROOT / "static" / "promptgen.html").read_text(encoding="utf-8")
    assert "function withNone(p)" in style_data_js
    assert "['无（不添加）','']" in style_data_js
    assert "data.pools=withNone(data.pools)" in style_data_js
    assert "['无（不添加）','']" in promptgen_html
    assert (ROOT / "static" / "style-configs.1701e5988310.json").is_file()


def test_gpu_creator_fifo_queue_cancel_and_cloud_isolation(tmp_path, monkeypatch):
    import time
    m = _load_server()
    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")
    started_jobs = []
    interrupts = []

    def fake_run(job):
        started_jobs.append(job["id"])

    monkeypatch.setattr(m, "run_job", fake_run)
    monkeypatch.setattr(m, "_interrupt_gpu_comfy", lambda job: interrupts.append(job["id"]))

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cookie = "jt_session=" + m._encode_session_cookie("gpu-queue-creator-session-123")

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

    try:
        base_body = {
            "workflow": "anima02", "prompt": "1girl, solo", "width": 768, "height": 1024,
            "batch": 1, "style_id": "original_sketch", "mode": "original",
        }
        st1, d1 = req("POST", "/api/generate", {**base_body, "generation_backend": "gpu", "client_request_id": "gq-1"})
        assert st1 == 200 and d1["status"] == "running"

        st2, d2 = req("POST", "/api/generate", {**base_body, "generation_backend": "gpu", "client_request_id": "gq-2"})
        assert st2 == 200 and d2["status"] == "queued" and d2["queue_position"] == 1
        assert m._jobs[d2["job_id"]]["creator_queued"] is True

        st3, d3 = req("POST", "/api/generate", {**base_body, "generation_backend": "gpu", "client_request_id": "gq-3"})
        assert st3 == 200 and d3["status"] == "queued" and d3["queue_position"] == 2

        # Cloud channel stays completely independent of GPU busy/queued state
        stc, dc = req("POST", "/api/generate", {**base_body, "generation_backend": "cloud", "client_request_id": "cloud-independent-1"})
        assert stc == 200 and dc["status"] == "running"
        m._jobs[dc["job_id"]]["status"] = "done"

        # Cancel queued job #3
        st_cq, _ = req("POST", "/api/creator-queue", {"action": "cancel", "job_id": d3["job_id"]})
        assert st_cq == 200
        assert m._jobs[d3["job_id"]]["status"] == "cancelled"

        # Cancel running GPU job #1 -> dispatches queued job #2 FIFO
        st_cr, _ = req("POST", "/api/creator-queue", {"action": "cancel_running", "job_id": d1["job_id"]})
        assert st_cr == 200
        assert m._jobs[d1["job_id"]]["status"] == "cancelled"
        deadline = time.time() + 3
        while time.time() < deadline and d2["job_id"] not in started_jobs:
            time.sleep(0.05)
        assert d1["job_id"] in interrupts
        assert d2["job_id"] in started_jobs
        assert m._jobs[d2["job_id"]]["status"] == "running"
    finally:
        srv.shutdown()
        srv.server_close()


def test_gpu_wait_progress_fast_fails_when_pid_missing(tmp_path, monkeypatch):
    import pytest
    m = _load_server()
    monkeypatch.setattr(m.time, "sleep", lambda _: None)

    def fake_http_json(url, data=None, timeout=30):
        if url.endswith("/queue"):
            return {"queue_running": [], "queue_pending": []}
        return {}

    monkeypatch.setattr(m, "http_json", fake_http_json)
    job = {"id": "j-missing", "progress_pct": 0}
    with pytest.raises(RuntimeError, match="已丢失"):
        m._wait_progress(job, "pid-gone", 0, 1, timeout=1800, comfy_url="http://127.0.0.1:28198")
    with pytest.raises(RuntimeError, match="已丢失"):
        m._comfy_wait_history(job, "pid-gone", "http://127.0.0.1:28198", timeout=2400)


def test_qwen21_gpu_workflow_t2i_i2i_and_health(tmp_path, monkeypatch):
    m = _load_server()
    t2i_graph, t2i_seed, (tw, th) = m.gpu_build_qwen21_graph("a girl by the window", None, "3:4", 12345)
    assert t2i_seed == 12345 and (tw, th) == (896, 1184)
    assert t2i_graph["5"]["class_type"] == "EmptyLatentImage"
    assert t2i_graph["10"]["class_type"] == "ViggleTurboSigmas"

    i2i_graph, i2i_seed, (iw, ih) = m.gpu_build_qwen21_graph("change coat to red", "ref.png", "1:1", 0)
    assert i2i_seed > 0 and (iw, ih) == (0, 0)
    assert i2i_graph["5"]["class_type"] == "LoadImage" and i2i_graph["5"]["inputs"]["image"] == "ref.png"
    assert i2i_graph["6"]["inputs"]["images.image_1"] == ["5", 0]

    monkeypatch.setattr(m, "_jobs", {})
    monkeypatch.setattr(m, "save_jobs", lambda: None)
    monkeypatch.setattr(m, "run_job", lambda job: None)
    monkeypatch.setattr(m, "GPU_COMFY_URL", "")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), m.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cookie = "jt_session=" + m._encode_session_cookie("qwen21-gpu-session-123456")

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

    try:
        st_h, health = req("GET", "/api/health")
        assert st_h == 200 and health["gpu_comfy_ok"] is False and "未配置" in health["gpu_error"]
        assert health["gpu_waiting"] == 0 and health["gpu_running"] == 0

        monkeypatch.setattr(m, "GPU_COMFY_URL", "http://127.0.0.1:28198")
        st1, d1 = req("POST", "/api/image-edit-generate", {
            "workflow": "qwen21_gpu", "params": {"prompt": "test t2i", "aspect_ratio": "1:1", "seed": 42},
            "media": {}, "client_request_id": "qwen21-1",
        })
        assert st1 == 200 and d1["status"] == "running"
        st2, d2 = req("POST", "/api/image-edit-generate", {
            "workflow": "qwen21_gpu", "params": {"prompt": "test t2i 2", "aspect_ratio": "3:4", "seed": 43},
            "media": {}, "client_request_id": "qwen21-2",
        })
        assert st2 == 200 and d2["status"] == "queued" and d2["generation_backend"] == "gpu"
        st_q, q = req("GET", "/api/image-edit-queue")
        assert st_q == 200 and q["gpu_running"] == 1 and q["gpu_waiting"] == 1
    finally:
        srv.shutdown()
        srv.server_close()
