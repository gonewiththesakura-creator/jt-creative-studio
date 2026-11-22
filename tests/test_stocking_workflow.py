"""Unit, HTTP, and browser tests for Qwen 2.1 Macro 1536 stocking rendering, thickness D-count, and single-image refine."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
import stocking_workflow


def test_stocking_graph_all_combinations_valid():
    for preset_id in stocking_workflow.STOCKING_PRESETS:
        for thickness in stocking_workflow.STOCKING_THICKNESSES:
            for level, profile in stocking_workflow.STRENGTH_PROFILES.items():
                g = stocking_workflow.build_graph(
                    "sample_anime.png",
                    preset_id=preset_id,
                    user_prompt="keep lavender ribbon",
                    protect_face=True,
                    denoise_level=level,
                    seed=123456,
                    thickness=thickness,
                )
                assert g["8"]["class_type"] == "LoadImage" and g["8"]["inputs"]["image"] == "sample_anime.png"
                assert g["476"]["class_type"] == "UNETLoader" and g["476"]["inputs"]["unet_name"] == "qwen_image_2.1_int8_convrot.safetensors"
                assert g["477"]["class_type"] == "CLIPLoader" and g["477"]["inputs"]["clip_name"] == "qwen3vl_8b_fp8_scaled.safetensors"
                assert g["478"]["class_type"] == "VAELoader" and g["478"]["inputs"]["vae_name"] == "qwen_image_2.1_vae_bf16.safetensors"
                assert g["483"]["class_type"] == "QwenImage21Cache"
                assert g["484"]["class_type"] == "TextEncodeQwenImage21"
                assert g["484"]["inputs"]["resolution"] == profile["resolution"]
                assert "keep lavender ribbon" in g["484"]["inputs"]["prompt"]
                if thickness != "default":
                    assert thickness.upper() in g["484"]["inputs"]["prompt"]
                assert g["18"]["class_type"] == "KSampler" and g["18"]["inputs"]["steps"] == profile["steps"]
                assert g["480"]["class_type"] == "VAEDecode"
                # Pixel-wise SegformerB2ClothesUltra stocking/leg-only mask composite onto original LoadImage("8").
                assert g["70"]["class_type"] == "LayerMask: SegformerB2ClothesUltra"
                assert g["70"]["inputs"]["left_leg"] is True and g["70"]["inputs"]["right_leg"] is True and g["70"]["inputs"]["pants"] is True
                assert g["70"]["inputs"]["face"] is False and g["70"]["inputs"]["hair"] is False and g["70"]["inputs"]["upper_clothes"] is False and g["70"]["inputs"]["skirt"] is False
                assert g["71"]["class_type"] == "GrowMask" and g["71"]["inputs"]["expand"] == 24
                assert g["63"]["class_type"] == "GrowMask" and g["63"]["inputs"]["expand"] == -25
                assert g["65"]["class_type"] == "ImageBlur" and g["65"]["inputs"]["blur_radius"] == 3
                assert g["67"]["class_type"] == "ImageCompositeMasked"
                assert g["67"]["inputs"]["destination"] == ["8", 0] and g["67"]["inputs"]["source"] == ["480", 0]
                assert g["67"]["inputs"]["resize_source"] is True
                assert g["68"]["class_type"] == "ImageBlend"
                assert g["68"]["inputs"]["blend_factor"] == stocking_workflow.BLEND_FACTORS[level]
                assert g["91"]["class_type"] == "SaveImage" and g["91"]["inputs"]["images"] == ["68", 0]
                assert not any(n["class_type"] in ("GroundingDinoSAMSegment (segment anything)", "FaceDetailer") for n in g.values())
                for nid, node in g.items():
                    for k, val in node["inputs"].items():
                        if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str):
                            assert val[0] in g, f"Dangling link {val} in {nid}.{k}"


def test_public_workflow_exposes_anime_stocking_render():
    assert "anime_stocking_render" in server.WORKFLOWS
    w = server.WORKFLOWS["anime_stocking_render"]
    assert w["kind"] == "rh_workflow"
    assert w.get("stocking_render") is True
    pw = server.public_workflow(w)
    preset_param = pw["rh_params"]["stocking_preset"]
    assert preset_param["ui_style"] == "chips"
    assert preset_param["default"] == "auto_preserve"
    option_values = [o["value"] for o in preset_param["options"]]
    assert option_values == [
        "auto_preserve",
        "5d_mocha_nude",
        "15d_milk_white",
        "15d_aurora_black",
        "25d_ash_gray",
        "50d_velvet_black",
    ]
    thick_param = pw["rh_params"]["stocking_thickness"]
    assert thick_param["ui_style"] == "chips"
    assert thick_param["default"] == "default"
    assert [o["value"] for o in thick_param["options"]] == ["default", "5d", "15d", "25d", "50d", "80d"]


def test_rh_build_stocking_graph_uses_deterministic_seed_and_thickness():
    w = server.WORKFLOWS["anime_stocking_render"]
    job = {
        "id": "job123",
        "provider_media": {"source_image": "rh_uploaded_abc.png"},
        "params": {
            "stocking_preset": "15d_aurora_black",
            "stocking_thickness": "80d",
            "denoise_level": "deep",
            "prompt": "",
            "seed": -1,
        },
    }
    g1 = server.rh_build_stocking_graph(job, w)
    g2 = server.rh_build_stocking_graph(job, w)
    assert g1["18"]["inputs"]["seed"] == g2["18"]["inputs"]["seed"]
    assert g1["18"]["inputs"]["seed"] >= 0
    assert g1["8"]["inputs"]["image"] == "rh_uploaded_abc.png"
    assert "80D" in g1["484"]["inputs"]["prompt"]
    assert g1["18"]["inputs"]["steps"] == 28


def test_single_image_stocking_generate_endpoint_and_runner(monkeypatch):
    """2026-11-21 Batch 2: POST /api/stocking-generate refines 1 image only, pairs Before/After, and checks ownership."""
    from test_membership_http import activate, json_request, membership_env, put_job, request
    from test_result_image_cache import png
    from test_server_review_regressions import panel as panel_fixture

    # Reuse lightweight offline HTTP harness from test_server_review_regressions.
    import importlib.util, tempfile, threading, http.server
    from test_server_review_regressions import SESSION_ID, running_server, session_cookie, json_request as raw_json_request

    spec = importlib.util.spec_from_file_location("stocking_single_panel", ROOT / "server.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    tmp = Path(tempfile.mkdtemp())
    m.DATA_DIR = tmp
    m.JOBS_DIR = tmp / "jobs"; m.JOBS_DIR.mkdir()
    m.JOBS_FILE = tmp / "jobs.json"
    m.FAVORITES_DIR = tmp / "favorites"; m.FAVORITES_DIR.mkdir()
    m.FAVORITES_FILE = tmp / "favorites.json"
    m._jobs = {}; m._favorites = {}
    m.save_jobs = lambda: None
    m._membership.enabled = False
    m.TOKEN = ""

    owner_hash = m._session_hash(SESSION_ID)
    m._jobs["src123456789"] = {
        "id": "src123456789", "workflow": "anima02", "style_id": "cold", "status": "done",
        "generation_backend": "cloud", "created": time.time(), "width": 768, "height": 1024, "batch": 4,
        "request_session_hash": owner_hash, "prompt": "silver hair girl",
        "images": [
            {"url": "https://rh.example/Base_0.png", "file": "Base_0.png", "file_type": "png", "remote": True},
            {"url": "https://rh.example/Refined_1.png", "file": "Refined_1.png", "file_type": "png", "remote": True,
             "stage_id": "stocking_refined", "stage_label": "精修", "compare_with": 2},
            {"url": "https://rh.example/Base_1.png", "file": "Base_1.png", "file_type": "png", "remote": True,
             "stage_id": "stocking_original", "stage_label": "原图", "compare_with": 1},
        ],
    }

    submitted = []
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return png((64, 64))

    monkeypatch.setattr(m.urllib.request, "urlopen", lambda req, timeout=None: Resp())
    monkeypatch.setattr(m, "rh_upload_file", lambda data, name, ctype=None: "api/" + name)
    monkeypatch.setattr(m, "rh_submit_stocking_graph", lambda job, w, g: submitted.append(g) or "rh-single-1")
    monkeypatch.setattr(m, "_rh_wait_task", lambda job, tid, *a: [
        {"url": "https://rh.example/JT_Creator_Stocking_Single_00001_.png", "outputType": "png"}
    ])
    monkeypatch.setattr(m, "prewarm_remote_previews", lambda job, items=None: None)
    started_jobs = []
    monkeypatch.setattr(m, "run_job", lambda j: started_jobs.append(j))

    with running_server(m) as httpd:
        cookie = session_cookie(m)
        other_cookie = session_cookie(m, "other-user-session-1234567890")
        # Other owner rejected with 404.
        st, _, _ = raw_json_request(httpd, "POST", "/api/stocking-generate",
                                    {"job_id": "src123456789", "image_index": 0, "stocking_preset": "15d_aurora_black"},
                                    cookie=other_cookie)
        assert st == 404
        # Invalid thickness rejected with 400.
        st, _, _ = raw_json_request(httpd, "POST", "/api/stocking-generate",
                                    {"job_id": "src123456789", "image_index": 0, "stocking_preset": "15d_aurora_black", "stocking_thickness": "999d"},
                                    cookie=cookie)
        assert st == 400
        # Refining an already-refined image (index 1) automatically targets its stocking_original partner (index 2).
        st, body, _ = raw_json_request(httpd, "POST", "/api/stocking-generate",
                                       {"job_id": "src123456789", "image_index": 1, "stocking_preset": "15d_aurora_black",
                                        "stocking_thickness": "5d", "stocking_strength": "deep"},
                                       cookie=cookie)
        assert st == 200 and body.get("job_id")
        job = started_jobs[0]
        assert job["stocking_refine_source"]["image_index"] == 2
        assert job["stocking_refine_source"]["image"]["url"] == "https://rh.example/Base_1.png"
        assert job["stocking_thickness"] == "5d" and job["stocking_strength"] == "deep"
        # Execute single-image rh_run: must NOT call stage-1 rh_submit, must produce paired Before/After.
        images = m.rh_run(job, m.JOBS_DIR / job["id"], m.WORKFLOWS["anima02"])
        assert len(submitted) == 1 and "5D" in submitted[0]["484"]["inputs"]["prompt"]
        assert [(im["stage_id"], im["compare_with"]) for im in images] == [
            ("stocking_refined", 1), ("stocking_original", 0)
        ]
        assert images[1]["url"] == "https://rh.example/Base_1.png"
        # Source details never leak through /api/job/<id>.
        job["status"] = "done"
        st, detail, _ = raw_json_request(httpd, "GET", "/api/job/" + job["id"], cookie=cookie)
        assert st == 200 and "stocking_refine_source" not in detail


def test_browser_single_image_refine_modal_submits_material_thickness_strength():
    """2026-11-21 Batch 2: clicking the per-image ✨ button opens #jtRefineModal and posts to /api/stocking-generate."""
    import json
    import mimetypes
    from urllib.parse import urlparse
    from playwright.sync_api import sync_playwright, expect
    from test_result_image_cache import png

    pic = png((64, 96))
    posted = []
    job = {
        "id": "base12345678", "status": "done", "generation_backend": "cloud", "style_id": "cold",
        "width": 768, "height": 1024, "batch": 1, "seed": 7, "created": time.time(),
        "images": [
            {"url": "/api/result-media/base12345678/0", "preview_url": "/api/rh-preview/base12345678/0?size=view",
             "thumb_url": "/api/rh-preview/base12345678/0?size=thumb"},
        ],
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-webgl"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        def serve(route):
            req = route.request
            path = urlparse(req.url).path
            if path == "/api/stocking-generate" and req.method == "POST":
                posted.append(json.loads(req.post_data or "{}"))
                return route.fulfill(json={"job_id": "ref123456789"})
            if path == "/api/auth/me": return route.fulfill(json={"enabled": False, "authenticated": False})
            if path == "/api/jobs": return route.fulfill(json=[job])
            if path.startswith("/api/rh-preview/"):
                return route.fulfill(body=pic, content_type="image/png", headers={"Cache-Control": "no-store"})
            if path.startswith("/api/"): return route.fulfill(json=[])
            file = ROOT / ("static/app.html" if path == "/" else path.lstrip("/"))
            if file.resolve().is_relative_to(ROOT / "static") and file.is_file():
                return route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
            return route.fulfill(status=404)
        page.route("**/*", serve)
        page.goto("http://fixture.test/")
        host = page.locator(".page-host:not([hidden])")
        expect(host.locator("#stb button")).to_have_count(6)
        shot = host.locator(".acc-shot").first
        expect(shot.locator("img")).to_be_visible()
        shot.hover()
        shot.locator("[data-refine]").click()
        modal = page.locator("#jtRefineModal")
        expect(modal).to_be_visible()
        modal.locator('.rf-chip[data-group="preset"][data-val="15d_aurora_black"]').click()
        modal.locator('.rf-chip[data-group="thickness"][data-val="50d"]').click()
        modal.locator('.rf-chip[data-group="strength"][data-val="deep"]').click()
        modal.locator("[data-rf=submit]").click()
        expect(modal).to_be_hidden()
        assert posted == [{
            "job_id": "base12345678",
            "image_index": 0,
            "stocking_preset": "15d_aurora_black",
            "stocking_thickness": "50d",
            "stocking_strength": "deep",
        }]
        browser.close()


def test_single_refine_attaches_to_parent_in_creator_scope_and_resolves_chained_root():
    """2026-11-22: child single-refine jobs collapse onto parent card in /api/jobs?scope=creator without lengthening the list."""
    import importlib.util, tempfile
    from test_server_review_regressions import SESSION_ID, running_server, session_cookie, json_request as raw_json_request

    spec = importlib.util.spec_from_file_location("stocking_inline_card_panel", ROOT / "server.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    tmp = Path(tempfile.mkdtemp())
    m.DATA_DIR = tmp
    m.JOBS_DIR = tmp / "jobs"; m.JOBS_DIR.mkdir()
    m.JOBS_FILE = tmp / "jobs.json"
    m.FAVORITES_DIR = tmp / "favorites"; m.FAVORITES_DIR.mkdir()
    m.FAVORITES_FILE = tmp / "favorites.json"
    m._jobs = {}; m._favorites = {}
    m.save_jobs = lambda: None
    m._membership.enabled = False
    m.TOKEN = ""

    owner_hash = m._session_hash(SESSION_ID)
    now = time.time()
    m._jobs["parent111111"] = {
        "id": "parent111111", "workflow": "anima02", "style_id": "cold", "status": "done",
        "generation_backend": "cloud", "created": now - 100, "width": 768, "height": 1360, "batch": 2,
        "request_session_hash": owner_hash, "prompt": "silver hair girl",
        "images": [
            {"url": "https://rh.example/Base_0.png", "file": "Base_0.png", "file_type": "png", "remote": True},
            {"url": "https://rh.example/Base_1.png", "file": "Base_1.png", "file_type": "png", "remote": True},
        ],
    }
    m._jobs["child1111111"] = {
        "id": "child1111111", "workflow": "anima02", "style_id": "cold", "status": "done",
        "generation_backend": "cloud", "created": now - 60, "width": 768, "height": 1360, "batch": 1,
        "request_session_hash": owner_hash, "prompt": "silver hair girl",
        "stocking_preset": "15d_aurora_black", "stocking_thickness": "15d", "stocking_strength": "standard",
        "stocking_refine_source": {"job_id": "parent111111", "image_index": 1, "image": {"url": "https://rh.example/Base_1.png", "remote": True}},
        "images": [
            {"url": "https://rh.example/Ref_1.png", "file": "Ref_1.png", "file_type": "png", "remote": True,
             "stage_id": "stocking_refined", "stage_label": "精修", "compare_with": 1},
            {"url": "https://rh.example/Base_1.png", "file": "Base_1.png", "file_type": "png", "remote": True,
             "stage_id": "stocking_original", "stage_label": "原图", "compare_with": 0},
        ],
    }
    # Chained refine targeting child1111111 still collapses onto root parent111111 image 1.
    m._jobs["child2222222"] = {
        "id": "child2222222", "workflow": "anima02", "style_id": "cold", "status": "running",
        "progress_pct": 45, "generation_backend": "cloud", "created": now - 10, "width": 768, "height": 1360, "batch": 1,
        "request_session_hash": owner_hash, "prompt": "silver hair girl",
        "stocking_preset": "50d_velvet_black", "stocking_thickness": "50d", "stocking_strength": "deep",
        "stocking_refine_source": {"job_id": "child1111111", "image_index": 0, "image": {"url": "https://rh.example/Base_1.png", "remote": True}},
        "images": [],
    }
    # Orphan refine whose parent no longer exists stays visible as its own row.
    m._jobs["orphan333333"] = {
        "id": "orphan333333", "workflow": "anima02", "style_id": "cold", "status": "done",
        "generation_backend": "cloud", "created": now - 5, "width": 768, "height": 1360, "batch": 1,
        "request_session_hash": owner_hash, "prompt": "old parent",
        "stocking_refine_source": {"job_id": "expired99999", "image_index": 0, "image": {"url": "https://rh.example/Old.png", "remote": True}},
        "images": [{"url": "https://rh.example/Orphan.png", "file": "Orphan.png", "file_type": "png", "remote": True}],
    }
    started = []
    m.run_job = lambda j: started.append(j)
    with running_server(m) as httpd:
        cookie = session_cookie(m)
        st, jobs_list, _ = raw_json_request(httpd, "GET", "/api/jobs?scope=creator", cookie=cookie)
        assert st == 200
        assert [j["id"] for j in jobs_list] == ["orphan333333", "parent111111"]
        parent = jobs_list[1]
        refs = parent.get("stocking_refines") or []
        assert [(r["job_id"], r["image_index"], r["status"]) for r in refs] == [
            ("child1111111", 1, "done"),
            ("child2222222", 1, "running"),
        ]
        # Public image comes from public_job_images (and proxies to /api/result-media/ when membership is enabled).
        assert refs[0]["image"]["file"] == "Ref_1.png"
        m._membership.enabled = True
        proxied = m.public_job_images(m._jobs["child1111111"])
        assert proxied[0]["url"] == "/api/result-media/child1111111/0"
        assert proxied[0]["thumb_url"] == "/api/rh-preview/child1111111/0?size=thumb"
        m._membership.enabled = False
        # Re-refining child1111111 resolves stocking_refine_source directly back to parent111111 index 1.
        m._jobs["child2222222"]["status"] = "done"
        st, body, _ = raw_json_request(httpd, "POST", "/api/stocking-generate",
                                       {"job_id": "child1111111", "image_index": 0, "stocking_preset": "15d_milk_white"},
                                       cookie=cookie)
        assert st == 200 and body.get("job_id")
        assert started[0]["stocking_refine_source"]["job_id"] == "parent111111"
        assert started[0]["stocking_refine_source"]["image_index"] == 1


def test_browser_in_card_slide_switch_and_lightbox_version_paging():
    """2026-11-22: attached stocking refines switch in-place on original card and page through 原图/精修 in #jtLightbox."""
    import mimetypes
    from urllib.parse import urlparse
    from playwright.sync_api import sync_playwright, expect
    from test_result_image_cache import png

    pic = png((64, 96))
    parent_job = {
        "id": "par123456789", "status": "done", "generation_backend": "cloud", "style_id": "cold",
        "width": 768, "height": 1360, "batch": 1, "seed": 99, "created": time.time(),
        "images": [
            {"url": "/api/result-media/par123456789/0", "preview_url": "/api/rh-preview/par123456789/0?size=view",
             "thumb_url": "/api/rh-preview/par123456789/0?size=thumb"},
        ],
        "stocking_refines": [
            {
                "job_id": "ref111111111", "image_index": 0, "status": "done", "progress_pct": 100,
                "stocking_preset": "15d_aurora_black", "stocking_thickness": "15d", "stocking_strength": "standard",
                "image": {"url": "/api/result-media/ref111111111/0", "preview_url": "/api/rh-preview/ref111111111/0?size=view",
                          "thumb_url": "/api/rh-preview/ref111111111/0?size=thumb"},
            },
            {
                "job_id": "ref222222222", "image_index": 0, "status": "done", "progress_pct": 100,
                "stocking_preset": "50d_velvet_black", "stocking_thickness": "50d", "stocking_strength": "deep",
                "image": {"url": "/api/result-media/ref222222222/0", "preview_url": "/api/rh-preview/ref222222222/0?size=view",
                          "thumb_url": "/api/rh-preview/ref222222222/0?size=thumb"},
            },
        ],
    }
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-webgl"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        def serve(route):
            path = urlparse(route.request.url).path
            if path == "/api/auth/me": return route.fulfill(json={"enabled": False, "authenticated": False})
            if path == "/api/jobs": return route.fulfill(json=[parent_job])
            if path.startswith(("/api/rh-preview/", "/api/result-media/")):
                return route.fulfill(body=pic, content_type="image/png", headers={"Cache-Control": "no-store"})
            if path.startswith("/api/"): return route.fulfill(json=[])
            file = ROOT / ("static/app.html" if path == "/" else path.lstrip("/"))
            if file.resolve().is_relative_to(ROOT / "static") and file.is_file():
                return route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
            return route.fulfill(status=404)
        page.route("**/*", serve)
        page.goto("http://fixture.test/")
        host = page.locator(".page-host:not([hidden])")
        # Only 1 group & 1 card in the feed (NOT 3 rows!).
        expect(host.locator(".acc-group")).to_have_count(1)
        expect(host.locator(".acc-shot")).to_have_count(1)
        shot = host.locator(".acc-shot").first
        # Defaults to newest refined slide (3/3: 天鹅绒黑 · 50D).
        expect(shot.locator(".acc-cmp-tr")).to_contain_text("天鹅绒黑 · 50D · 3/3")
        assert shot.locator("img").get_attribute("src") == "/api/rh-preview/ref222222222/0?size=thumb"
        # Clicking left arrow inside card switches to 2/3 then 1/3 (原图) without opening lightbox.
        shot.hover()
        shot.locator('[data-slide="-1"]').click()
        expect(page.locator("#jtLightbox")).to_be_hidden()
        expect(shot.locator(".acc-cmp-tr")).to_contain_text("极光黑 · 15D · 2/3")
        assert shot.locator("img").get_attribute("src") == "/api/rh-preview/ref111111111/0?size=thumb"
        shot.locator('[data-slide="-1"]').click()
        expect(shot.locator(".acc-cmp-tr")).to_contain_text("原图 · 1/3")
        assert shot.locator("img").get_attribute("src") == "/api/rh-preview/par123456789/0?size=thumb"
        # Clicking card opens #jtLightbox on 原图 (1 / 3); clicking next flips into compare slides (2 / 3 -> 3 / 3).
        shot.click()
        box = page.locator("#jtLightbox")
        expect(box).to_be_visible()
        expect(box.locator(".lb-note")).to_contain_text("原图 · 1 / 3")
        expect(box.locator(".lb-cmp")).to_have_count(0)
        box.locator("[data-lb=next]").click()
        expect(box.locator(".lb-note")).to_contain_text("极光黑 · 15D")
        expect(box.locator(".lb-cmp")).to_be_visible()
        # Toggle pure refined view <-> split compare.
        box.locator("[data-lb=cmp]").click()
        expect(box.locator(".lb-cmp")).to_have_count(0)
        expect(box.locator("[data-lb=cmp]")).to_contain_text("拖动对比")
        box.locator("[data-lb=cmp]").click()
        expect(box.locator(".lb-cmp")).to_be_visible()
        # Flip next to 3 / 3.
        box.locator("[data-lb=next]").click()
        expect(box.locator(".lb-note")).to_contain_text("天鹅绒黑 · 50D")
        browser.close()


def test_creator_cloud_queue_dispatch_and_cancel_refunds_quota(monkeypatch, tmp_path):
    """2026-11-22 Batch 3: Creator cloud generate & single-refine enqueue when busy, dispatch FIFO on completion, and refund on cancel."""
    from test_membership_http import activate, json_request, membership_env
    from test_server_review_regressions import panel as make_panel

    # Reuse membership_env fixture pattern cleanly.
    import importlib.util
    spec = importlib.util.spec_from_file_location("creator_queue_panel", ROOT / "server.py")
    p_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(p_mod)
    p_mod.DATA_DIR = tmp_path
    p_mod.JOBS_DIR = tmp_path / "jobs"; p_mod.JOBS_DIR.mkdir()
    p_mod.JOBS_FILE = tmp_path / "jobs.json"
    p_mod.FAVORITES_DIR = tmp_path / "favorites"; p_mod.FAVORITES_DIR.mkdir()
    p_mod.FAVORITES_FILE = tmp_path / "favorites.json"
    p_mod._jobs = {}; p_mod._favorites = {}
    p_mod.save_jobs = lambda: None
    p_mod.TOKEN = ""

    env_gen = membership_env.__wrapped__(p_mod, tmp_path, monkeypatch)
    env = next(env_gen)
    try:
        activate(env, "alice", image_units=10, max_concurrent=1)
        activate(env, "bob", image_units=10, max_concurrent=1)
        alice_id = env.users["alice"]["id"]
        owner_hash = env.panel._session_hash(env.users["alice"]["owner_key"])

        started = []
        monkeypatch.setattr(env.panel, "run_job", lambda j: started.append(j["id"]))

        env.panel._jobs["parent000001"] = {
            "id": "parent000001", "workflow": "anima02", "style_id": "cold", "status": "done",
            "generation_backend": "cloud", "created": time.time() - 30, "width": 768, "height": 1024, "batch": 1,
            "request_session_hash": owner_hash, "prompt": "silver hair girl",
            "images": [{"url": "https://rh.example/Base_0.png", "file": "Base_0.png", "file_type": "png", "remote": True}],
        }

        # 1. First cloud generate starts immediately.
        st, r1, _ = json_request(env, "POST", "/api/generate", {
            "workflow": "anima02", "prompt": "girl 1", "generation_backend": "cloud",
            "style_id": "cold", "batch": 1, "width": 768, "height": 1024, "client_request_id": "q-req-1",
        }, user="alice")
        assert st == 200 and r1["status"] == "running", (st, r1)
        jid1 = r1["job_id"]
        assert started == [jid1]
        assert env.store.get_entitlement(alice_id)["image_available"] == 9

        # 2. Second cloud generate while 1st is running (member concurrency=1) queues instead of 429!
        st, r2, _ = json_request(env, "POST", "/api/generate", {
            "workflow": "anima02", "prompt": "girl 2", "generation_backend": "cloud",
            "style_id": "cold", "batch": 2, "width": 768, "height": 1024, "client_request_id": "q-req-2",
        }, user="alice")
        assert st == 200 and r2["status"] == "queued" and r2["queue_position"] == 1, (st, r2)
        jid2 = r2["job_id"]
        assert started == [jid1]
        assert env.store.get_entitlement(alice_id)["image_available"] == 7

        # 3. Single-image stocking refine also enters the same creator FIFO queue as #2!
        st, r3, _ = json_request(env, "POST", "/api/stocking-generate", {
            "job_id": "parent000001", "image_index": 0, "stocking_preset": "15d_aurora_black",
            "stocking_thickness": "15d", "stocking_strength": "standard",
        }, user="alice")
        assert st == 200 and r3["status"] == "queued" and r3["queue_position"] == 2
        jid3 = r3["job_id"]
        assert env.store.get_entitlement(alice_id)["image_available"] == 6

        # 4. /api/jobs?scope=creator exposes queue_position on both top-level queued job and attached stocking_refines.
        st, jobs_list, _ = json_request(env, "GET", "/api/jobs?scope=creator", user="alice")
        assert st == 200
        by_id = {j["id"]: j for j in jobs_list}
        assert by_id[jid2]["status"] == "queued" and by_id[jid2]["queue_position"] == 1
        refs = by_id["parent000001"]["stocking_refines"]
        assert len(refs) == 1 and refs[0]["job_id"] == jid3 and refs[0]["status"] == "queued" and refs[0]["queue_position"] == 2

        # 5. Another user cannot cancel alice's queued job; running job cannot be cancelled via queue cancel.
        st, _, _ = json_request(env, "POST", "/api/creator-queue", {"action": "cancel", "job_id": jid2}, user="bob")
        assert st == 404
        st, _, _ = json_request(env, "POST", "/api/creator-queue", {"action": "cancel", "job_id": jid1}, user="alice")
        assert st in (404, 409)

        # 6. Cancelling queued refine job #3 immediately refunds its reserved unit and hides it from stocking_refines.
        st, c3, _ = json_request(env, "POST", "/api/creator-queue", {"action": "cancel", "job_id": jid3}, user="alice")
        assert st == 200 and c3["ok"] is True
        assert env.store.get_entitlement(alice_id)["image_available"] == 7
        st, jobs_after, _ = json_request(env, "GET", "/api/jobs?scope=creator", user="alice")
        assert "stocking_refines" not in {j["id"]: j for j in jobs_after}["parent000001"]

        # 7. Finishing job #1 and dispatching immediately starts queued job #2!
        with env.panel._lock_jobs:
            env.panel._jobs[jid1]["status"] = "done"
        env.panel._membership.settle(env.panel._jobs[jid1])
        env.panel.dispatch_video_queue()
        assert env.panel._jobs[jid2]["status"] == "running"
        assert started == [jid1, jid2]
    finally:
        try:
            next(env_gen)
        except StopIteration:
            pass


def test_browser_creator_queue_display_and_cancel_button():
    """2026-11-22 Batch 3: Creator feed displays queued position & cancel buttons for both batch jobs and attached refines."""
    import json, mimetypes
    from urllib.parse import urlparse
    from playwright.sync_api import sync_playwright, expect
    from test_result_image_cache import png

    pic = png((64, 96))
    cancelled = []
    now = time.time()
    feed_jobs = [
        {
            "id": "queued111111", "status": "queued", "creator_queued": True, "queue_position": 1,
            "generation_backend": "cloud", "style_id": "cold", "width": 768, "height": 1024, "batch": 1,
            "created": now, "images": [],
        },
        {
            "id": "parent222222", "status": "done", "generation_backend": "cloud", "style_id": "cold",
            "width": 768, "height": 1024, "batch": 1, "created": now - 60,
            "images": [
                {"url": "/api/result-media/parent222222/0", "preview_url": "/api/rh-preview/parent222222/0?size=view",
                 "thumb_url": "/api/rh-preview/parent222222/0?size=thumb"},
            ],
            "stocking_refines": [
                {
                    "job_id": "qref33333333", "image_index": 0, "status": "queued", "creator_queued": True,
                    "queue_position": 2, "progress_pct": 0, "stocking_preset": "15d_aurora_black",
                    "stocking_thickness": "15d", "stocking_strength": "standard", "image": None,
                },
            ],
        },
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-webgl"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        def serve(route):
            req = route.request
            path = urlparse(req.url).path
            if path == "/api/creator-queue" and req.method == "POST":
                payload = json.loads(req.post_data or "{}")
                cancelled.append(payload)
                return route.fulfill(json={"ok": True, "job_id": payload.get("job_id")})
            if path == "/api/auth/me": return route.fulfill(json={"enabled": False, "authenticated": False})
            if path == "/api/jobs": return route.fulfill(json=feed_jobs)
            if path.startswith("/api/rh-preview/"):
                return route.fulfill(body=pic, content_type="image/png", headers={"Cache-Control": "no-store"})
            if path.startswith("/api/"): return route.fulfill(json=[])
            file = ROOT / ("static/app.html" if path == "/" else path.lstrip("/"))
            if file.resolve().is_relative_to(ROOT / "static") and file.is_file():
                return route.fulfill(body=file.read_bytes(), content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
            return route.fulfill(status=404)
        page.route("**/*", serve)
        page.goto("http://fixture.test/")
        host = page.locator(".page-host:not([hidden])")
        expect(host.locator(".acc-group")).to_have_count(2)
        # Queued batch job shows position and 取消排队 button.
        qgroup = host.locator('.acc-group[data-job="queued111111"]')
        expect(qgroup).to_contain_text("排队 · 第 1 位")
        qgroup.locator('[data-cancel-queue="queued111111"]').click()
        # Queued single-refine badge on parent card shows position and inline × cancel button (without opening lightbox).
        pgroup = host.locator('.acc-group[data-job="parent222222"]')
        expect(pgroup).to_contain_text("精修排队 · 第 2 位")
        pgroup.locator('[data-cancel-queue="qref33333333"]').click()
        expect(page.locator("#jtLightbox")).to_have_count(0)
        assert cancelled == [
            {"action": "cancel", "job_id": "queued111111"},
            {"action": "cancel", "job_id": "qref33333333"},
        ]
        browser.close()
