#!/usr/bin/env python
"""H3 人物替换 / 动作迁移 —— 一个工作流, 两套模式开关 (RunningHub /task/openapi/create 的 API 格式)

  --mode single : 整段一次生成 (动作最稳, 积分较高; 10s 约 92)
  --mode split  : 每 5 秒一段, 段内各自生成后在同一工作流里拼接 (省积分, 接缝取景可能轻微跳变)
  --task replace  : 人物替换 (保留源视频场景, 只换人)
  --task transfer : 动作迁移 (人物图 + 可选 --bg 背景图 -> 新场景里复现源视频动作)
两种模式共用: Turbo 4 步 LoRA + Fun ControlNet 姿态锁(DWPose) + 六段式提示词 + 源视频原音轨。

用法: RH_KEY=... python h3_workflow.py --video v.mp4 --image person.png [--bg bg.png] \
        --prompt p_six.txt [--prompt p2.txt ...每段一份] --mode split --task replace [--dry]
--dry 只写出 API JSON(上传用占位名), 不提交。
"""
import argparse, json, math, os, subprocess, sys, urllib.request, urllib.error
sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--video", required=True); ap.add_argument("--image", required=True); ap.add_argument("--bg")
ap.add_argument("--prompt", action="append", required=True)
ap.add_argument("--mode", choices=["single", "split"], default="split"); ap.add_argument("--task", choices=["replace", "transfer"], default="replace")
ap.add_argument("--w", type=int, default=640); ap.add_argument("--h", type=int, default=1152)
ap.add_argument("--seg", type=int, default=121, help="split 模式每段保留帧数(24fps, 121≈5s)")
ap.add_argument("--steps", type=int, default=4); ap.add_argument("--seed", type=int, default=42); ap.add_argument("--cstr", type=float, default=0.8)
ap.add_argument("--lora", default="minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors")
ap.add_argument("--out", default="h3_workflow_api.json"); ap.add_argument("--dry", action="store_true")
a = ap.parse_args()

def valid_len(n):  # H3 生成帧数必须 17k+5
    return 17 * math.ceil(max(n - 5, 0) / 17) + 5
total = round(float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", a.video],
                                   capture_output=True, text=True).stdout) * 24) if not a.dry else 242
if a.mode == "single":
    segs = [(0, valid_len(total), total)]
else:
    n = math.ceil(total / a.seg)
    segs = [(i * a.seg, valid_len(a.seg + 3), min(a.seg, total - i * a.seg)) for i in range(n)]
prompts = [open(p, encoding="utf-8").read().strip() for p in a.prompt]
if len(prompts) not in (1, len(segs)):
    sys.exit(f"提示词份数应为 1 或 {len(segs)}(每段一份), 现在 {len(prompts)}")

H = "https://www.runninghub.ai"; K = os.environ.get("RH_KEY", "")
def up(p):
    if a.dry: return os.path.basename(p)
    o = subprocess.run(["curl", "-s", "-H", f"Authorization: Bearer {K}", "-F", f"file=@{p}", H + "/openapi/v2/media/upload/binary"], capture_output=True, text=True).stdout
    return json.loads(o)["data"]["fileName"]
vname = up(a.video); iname = up(a.image); bname = up(a.bg) if a.bg else None

def loadvid(skip, cap, **kw):
    return {"class_type": "VHS_LoadVideo", "inputs": {"video": vname, "force_rate": 24, "custom_width": 0, "custom_height": 0,
            "frame_load_cap": cap, "skip_first_frames": skip, "select_every_nth": 1, "format": "AnimateDiff", **kw}}
g = {
 "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_ref2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
 "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax", "device": "default"}},
 "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
 "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
 "5": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": a.lora, "strength_model": 1.0}},
 "6": {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": ["5", 0], "shift_video": 12.0, "shift_audio": 3.0}},
 "7": {"class_type": "LoadImage", "inputs": {"image": iname}},
 "8": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
 "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": a.seed}},
 "10": loadvid(0, total),  # 全长源视频: 取原音轨
 "30": {"class_type": "ModelPatchLoader", "inputs": {"name": "minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors"}},
}
if bname:
    g["70"] = {"class_type": "LoadImage", "inputs": {"image": bname}}

tail = None
for i, (start, gen, keep) in enumerate(segs):
    b = 100 * (i + 1); P = lambda k: str(b + k)
    g[P(0)] = loadvid(start, gen)
    g[P(1)] = {"class_type": "ImageScale", "inputs": {"image": [P(0), 0], "upscale_method": "bilinear", "width": a.w, "height": a.h, "crop": "center"}}
    g[P(2)] = {"class_type": "DWPreprocessor", "inputs": {"image": [P(1), 0], "detect_hand": "enable", "detect_body": "enable", "detect_face": "enable",
               "resolution": 512, "bbox_detector": "yolox_l.onnx", "pose_estimator": "dw-ll_ucoco_384.onnx"}}
    g[P(3)] = {"class_type": "MiniMaxH3FunControlNetApply", "inputs": {"model": ["6", 0], "model_patch": ["30", 0], "vae": ["3", 0], "strength": a.cstr, "control_video": [P(2), 0]}}
    ref = {"clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0], "prompt": prompts[i if len(prompts) > 1 else 0], "width": a.w, "height": a.h,
           "length": gen, "ref_image_size": "match", "ref_images.ref_image_0": ["7", 0],
           "ref_videos.ref_video_0": [P(0), 0], "ref_video_audios.ref_video_audio_0": [P(0), 2]}
    if bname: ref["ref_images.ref_image_1"] = ["70", 0]
    if a.task == "transfer" and not bname: pass  # 人物图自带背景时无需背景图
    g[P(4)] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": ref}
    g[P(5)] = {"class_type": "BasicGuider", "inputs": {"model": [P(3), 0], "conditioning": [P(4), 0]}}
    g[P(6)] = {"class_type": "BasicScheduler", "inputs": {"model": [P(3), 0], "scheduler": "beta", "steps": a.steps, "denoise": 1.0}}
    g[P(7)] = {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": [P(5), 0], "sampler": ["8", 0], "sigmas": [P(6), 0], "latent_image": [P(4), 1]}}
    g[P(8)] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [P(7), 0]}}
    g[P(9)] = {"class_type": "VAEDecode", "inputs": {"samples": [P(8), 0], "vae": ["3", 0]}}
    g[P(10)] = {"class_type": "ImageFromBatch", "inputs": {"image": [P(9), 0], "batch_index": 0, "length": keep}}
    if tail is None: tail = [P(10), 0]
    else:
        g[P(11)] = {"class_type": "ImageBatch", "inputs": {"image1": tail, "image2": [P(10), 0]}}; tail = [P(11), 0]

g["90"] = {"class_type": "CreateVideo", "inputs": {"images": tail, "audio": ["10", 2], "fps": 24.0}}
g["91"] = {"class_type": "SaveVideo", "inputs": {"video": ["90", 0], "filename_prefix": f"native/h3_{a.task}_{a.mode}", "format": "mp4", "codec": "h264"}}
json.dump(g, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"模式={a.mode} 任务={a.task} 源帧={total} 分段={[(s, gen, keep) for s, gen, keep in segs]} 节点={len(g)} -> {a.out}")
if a.dry: sys.exit()
body = {"apiKey": K, "workflow": json.dumps(g), "workflowId": "1904136902449209346"}
r = urllib.request.Request(H + "/task/openapi/create", json.dumps(body).encode(), {"Content-Type": "application/json"})
try: t = urllib.request.urlopen(r, timeout=120).read().decode()
except urllib.error.HTTPError as e: t = e.read().decode()
j = json.loads(t)
if j.get("code") == 0: print("TASK", j["data"]["taskId"])
else:
    try:
        m = json.loads(j["msg"]); print(m["error"]["details"][:300])
        for k, v in m.get("node_errors", {}).items(): print(k, v["class_type"], [(e["type"], e["details"][:200]) for e in v["errors"]])
    except Exception: print(t[:800])
