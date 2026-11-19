"""H3 pose replace / transfer in the packaged video UI, with upload and generation intercepted."""
import io
import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image
import pytest
from playwright.sync_api import expect
from test_app_shell import browser, serve_page, current

ROOT = Path(__file__).resolve().parents[1]


def make_clip(tmp_path, seconds=3):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    clip = tmp_path / "dance.webm"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"color=c=gray:s=64x112:d={seconds}:r=24",
                    "-c:v", "libvpx", "-b:v", "50k", str(clip)], check=True)
    return clip


def png(tmp_path, name, color):
    path = tmp_path / name
    Image.new("RGB", (40, 72), color).save(path, format="PNG")
    return path


@pytest.mark.parametrize("keep_background", [True, False])
@pytest.mark.parametrize("width", [390, 1440])
def test_h3_pose_form_uploads_and_submits(browser, tmp_path, keep_background, width):
    workflow = "h3_pose"
    page = browser.new_page(viewport={"width": width, "height": 1000}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    serve_page(page, block_scene=True)
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    page.route("**/api/workflows", lambda r: r.fulfill(json=config["workflows"]))
    jobs, submitted, uploads = [], [], []
    page.route("**/api/video-queue", lambda r: r.fulfill(json={"jobs": jobs, "running": 0, "waiting": len(jobs), "limit": 2}))

    def upload(route):
        uploads.append(route.request.post_data_json)
        route.fulfill(json={"upload_id": str(len(uploads))})

    page.route("**/api/upload-start", upload)
    page.route("**/api/upload-chunk?*", lambda r: r.fulfill(json={"offset": len(r.request.post_data_buffer)}))
    page.route("**/api/upload-finish", lambda r: r.fulfill(json={"uploadToken": "token-" + r.request.post_data_json["upload_id"]}))

    def generate(route):
        payload = route.request.post_data_json
        submitted.append(payload)
        jobs.append(dict(id="a" * 12, workflow=workflow, wf_name="pose", status="queued", position=1, editable=True,
                         revision=0, media={"source_video": "dance.webm"}, params=payload["params"],
                         prompt=payload["prompt"], created=1, style_id="video", images=[]))
        route.fulfill(json={"job_id": "a" * 12})

    page.route("**/api/video-generate", generate)
    try:
        page.goto("http://fixture.test/video")
        host = current(page)
        host.locator(".wb-scheme").click()
        host.locator(f".wb-card[data-pick={workflow}]").click()
        expect(host.locator("[data-media-key=source_video]")).to_be_visible()
        expect(host.locator('.wb-card[data-pick=h3_pose_replace]')).to_have_count(0)
        expect(host.locator('[data-slot=background_image]')).to_be_hidden()
        toggle = host.locator('[data-toggle-for=param_keep_background]')
        expect(toggle).to_have_attribute('aria-pressed', 'true')
        if not keep_background:
            toggle.click()
            expect(toggle).to_have_attribute('aria-pressed', 'false')
        images = "0 / 1" if keep_background else "0 / 2"
        expect(host.locator(".compact-media-tab[data-media-type=video] .compact-count")).to_have_text("0 / 1")
        expect(host.locator(".compact-media-tab[data-media-type=image] .compact-count")).to_have_text(images)
        prompt = host.locator("#param_prompt")
        expect(prompt).to_be_visible()
        assert prompt.input_value() == ""
        expect(host.locator("#param_mode")).to_have_value("split")

        host.locator("[data-media-key=source_video] input[type=file]").set_input_files(str(make_clip(tmp_path)))
        expect(host.locator("[data-media-key=source_video] .fn")).to_contain_text("已上传")
        expect(host.locator("#param_duration")).to_have_value("3", timeout=15000)
        host.locator(".compact-media-tab[data-media-type=image]").click()
        expect(host.locator("[data-media-key=person_image]")).to_be_visible()
        host.locator("[data-media-key=person_image] input[type=file]").set_input_files(str(png(tmp_path, "person.png", "navy")))
        expect(host.locator("[data-media-key=person_image] .fn")).to_contain_text("已上传")
        if not keep_background:
            bg = host.locator("[data-media-key=background_image]")
            expect(bg).to_be_visible()
            bg.locator("input[type=file]").set_input_files(str(png(tmp_path, "hall.png", "maroon")))
            expect(bg.locator(".fn")).to_contain_text("已上传")
        host.locator("#param_mode").select_option("single")
        host.locator("#genBtn").click()
        expect(host.locator(".task-badge")).to_contain_text("排队")
        assert len(submitted) == 1, submitted
        payload = submitted[0]
        assert payload["workflow"] == workflow
        assert payload["media"]["source_video"].startswith("token-") and payload["media"]["person_image"].startswith("token-")
        assert payload["params"]["mode"] == "single" and payload["params"]["duration"] == 3
        assert payload["params"]["keep_background"] is keep_background
        assert payload["params"].get("prompt", "") == ""
        assert {u["input_key"] for u in uploads} >= {"source_video", "person_image"}
        page.screenshot(path=str(tmp_path / f"{workflow}-{width}.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors, errors
    finally:
        page.close()
