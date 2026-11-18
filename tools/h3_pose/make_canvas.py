#!/usr/bin/env python
"""生成 ComfyUI 画布格式(可 Load/拖入)的 H3 工作流: 一张画布里两套模式(A 单次整段 / B 5秒分段), 用「静音(Ctrl+M)」切换。
用法: python make_canvas.py [--task replace|transfer] [--bg] [--prompt 文件] [--video 名] [--image 名] [--frames 242] -o out.json
"""
import argparse, json, math, sys
sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--task", default="replace"); ap.add_argument("--bg", action="store_true")
ap.add_argument("--prompt", default=None); ap.add_argument("--video", default="source_video.mp4"); ap.add_argument("--image", default="person.png")
ap.add_argument("--bgname", default="background.png"); ap.add_argument("--frames", type=int, default=242)
ap.add_argument("--w", type=int, default=640); ap.add_argument("--h", type=int, default=1152); ap.add_argument("--default", default="B", choices=["A", "B"])
ap.add_argument("-o", default="h3_canvas.json"); a = ap.parse_args()
PROMPT = open(a.prompt, encoding="utf-8").read().strip() if a.prompt else "(在此粘贴六段式提示词, 见 六段式_*.txt 样例)"
vl = lambda n: 17 * math.ceil(max(n - 5, 0) / 17) + 5
TOTAL, SEG = a.frames, 121
LORA = "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors"

# ---- 节点规格: widgets 顺序 / 输出类型 / 链接输入类型 ----
T = {"model": "MODEL", "clip": "CLIP", "vae": "VAE", "audio_vae": "VAE", "image": "IMAGE", "conditioning": "CONDITIONING", "noise": "NOISE",
     "guider": "GUIDER", "sampler": "SAMPLER", "sigmas": "SIGMAS", "latent_image": "LATENT", "av_latent": "LATENT", "samples": "LATENT",
     "model_patch": "MODEL_PATCH", "control_video": "IMAGE", "images": "IMAGE", "audio": "AUDIO", "video": "VIDEO", "image1": "IMAGE", "image2": "IMAGE"}
def ltype(n):
    if n.startswith("ref_images"): return "IMAGE"
    if n.startswith("ref_video_audios"): return "AUDIO"
    if n.startswith("ref_videos"): return "IMAGE"
    return T[n]
S = {  # class: (widget名列表, [输出(name,type)])
 "UNETLoader": (["unet_name", "weight_dtype"], [("MODEL", "MODEL")]),
 "CLIPLoader": (["clip_name", "type", "device"], [("CLIP", "CLIP")]),
 "VAELoader": (["vae_name"], [("VAE", "VAE")]),
 "LoraLoaderModelOnly": (["lora_name", "strength_model"], [("MODEL", "MODEL")]),
 "MiniMaxH3SigmaShift": (["shift_video", "shift_audio"], [("MODEL", "MODEL")]),
 "LoadImage": (["image", "_upload"], [("IMAGE", "IMAGE"), ("MASK", "MASK")]),
 "KSamplerSelect": (["sampler_name"], [("SAMPLER", "SAMPLER")]),
 "RandomNoise": (["noise_seed", "_cag"], [("NOISE", "NOISE")]),
 "VHS_LoadVideo": ([], [("IMAGE", "IMAGE"), ("frame_count", "INT"), ("audio", "AUDIO"), ("video_info", "VHS_VIDEOINFO")]),
 "ModelPatchLoader": (["name"], [("MODEL_PATCH", "MODEL_PATCH")]),
 "ImageScale": (["upscale_method", "width", "height", "crop"], [("IMAGE", "IMAGE")]),
 "DWPreprocessor": (["detect_hand", "detect_body", "detect_face", "resolution", "bbox_detector", "pose_estimator"], [("IMAGE", "IMAGE"), ("POSE_KEYPOINT", "POSE_KEYPOINT")]),
 "MiniMaxH3FunControlNetApply": (["strength"], [("MODEL", "MODEL")]),
 "MiniMaxH3ReferenceToVideo": (["prompt", "width", "height", "length", "ref_image_size"], [("positive", "CONDITIONING"), ("LATENT", "LATENT")]),
 "BasicGuider": ([], [("GUIDER", "GUIDER")]),
 "BasicScheduler": (["scheduler", "steps", "denoise"], [("SIGMAS", "SIGMAS")]),
 "SamplerCustomAdvanced": ([], [("output", "LATENT"), ("denoised_output", "LATENT")]),
 "LTXVSeparateAVLatent": ([], [("video_latent", "LATENT"), ("audio_latent", "LATENT")]),
 "VAEDecode": ([], [("IMAGE", "IMAGE")]),
 "ImageFromBatch": (["batch_index", "length"], [("IMAGE", "IMAGE")]),
 "ImageBatch": ([], [("IMAGE", "IMAGE")]),
 "CreateVideo": (["fps"], [("VIDEO", "VIDEO")]),
 "SaveVideo": (["filename_prefix", "format", "codec"], []),
 "Note": (["text"], []),
}
nodes = {}   # id -> dict(class_type, inputs(API风格), title, pos, size, mode)
def add(i, cls, inputs, x, y, w=300, h=120, title=None, mode=0):
    nodes[i] = {"class_type": cls, "inputs": inputs, "pos": [x, y], "size": [w, h], "title": title, "mode": mode}

def loadvid(skip, cap): return {"video": a.video, "force_rate": 24, "custom_width": 0, "custom_height": 0, "frame_load_cap": cap, "skip_first_frames": skip, "select_every_nth": 1, "format": "AnimateDiff"}
# ---- 共享节点 (左侧) ----
add(1, "UNETLoader", {"unet_name": "minimax_h3_ref2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}, 0, 0, 340, 90, "H3 模型")
add(2, "CLIPLoader", {"clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax", "device": "default"}, 0, 130, 340, 110, "H3 文本编码器")
add(3, "VAELoader", {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}, 0, 280, 340, 70, "视频 VAE")
add(4, "VAELoader", {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}, 0, 390, 340, 70, "音频 VAE")
add(5, "LoraLoaderModelOnly", {"model": ["1", 0], "lora_name": LORA, "strength_model": 1.0}, 380, 0, 330, 90, "Turbo 4步 LoRA")
add(6, "MiniMaxH3SigmaShift", {"model": ["5", 0], "shift_video": 12.0, "shift_audio": 3.0}, 380, 130, 330, 90, "Sigma Shift 12/3")
add(7, "LoadImage", {"image": a.image, "_upload": "image"}, 0, 500, 340, 330, "人物图 (参考图1)")
add(8, "KSamplerSelect", {"sampler_name": "euler"}, 380, 260, 330, 70, "euler")
add(9, "RandomNoise", {"noise_seed": 42, "_cag": "fixed"}, 380, 370, 330, 90, "种子(固定)")
add(10, "VHS_LoadVideo", loadvid(0, TOTAL), 380, 500, 330, 330, "全长源视频(取原音轨)")
add(30, "ModelPatchLoader", {"name": "minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors"}, 380, 870, 330, 70, "姿态控制 Fun ControlNet")
if a.bg: add(70, "LoadImage", {"image": a.bgname, "_upload": "image"}, 0, 870, 340, 330, "背景图 (参考图2, 动作迁移用)")

def branch(b, y0, start, gen, keep, label):
    P = lambda k: str(b + k)
    X = 800
    add(b + 0, "VHS_LoadVideo", loadvid(start, gen), X, y0, 330, 330, f"{label} 源视频段")
    add(b + 1, "ImageScale", {"image": [P(0), 0], "upscale_method": "bilinear", "width": a.w, "height": a.h, "crop": "center"}, X + 360, y0, 300, 130, "缩放到生成尺寸")
    add(b + 2, "DWPreprocessor", {"image": [P(1), 0], "detect_hand": "enable", "detect_body": "enable", "detect_face": "enable", "resolution": 512,
        "bbox_detector": "yolox_l.onnx", "pose_estimator": "dw-ll_ucoco_384.onnx"}, X + 360, y0 + 170, 300, 180, "DWPose 姿态")
    add(b + 3, "MiniMaxH3FunControlNetApply", {"model": ["6", 0], "model_patch": ["30", 0], "vae": ["3", 0], "strength": 0.8, "control_video": [P(2), 0]}, X + 700, y0, 300, 130, "姿态锁(强度0.8)")
    ref = {"clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0], "prompt": PROMPT, "width": a.w, "height": a.h, "length": gen, "ref_image_size": "match",
           "ref_images.ref_image_0": ["7", 0], "ref_videos.ref_video_0": [P(0), 0], "ref_video_audios.ref_video_audio_0": [P(0), 2]}
    if a.bg: ref["ref_images.ref_image_1"] = ["70", 0]
    add(b + 4, "MiniMaxH3ReferenceToVideo", ref, X + 700, y0 + 170, 420, 330, "H3 参考生成(六段式提示词)")
    add(b + 5, "BasicGuider", {"model": [P(3), 0], "conditioning": [P(4), 0]}, X + 1160, y0, 220, 60, "Guider")
    add(b + 6, "BasicScheduler", {"model": [P(3), 0], "scheduler": "beta", "steps": 4, "denoise": 1.0}, X + 1160, y0 + 100, 260, 110, "4 步 beta")
    add(b + 7, "SamplerCustomAdvanced", {"noise": ["9", 0], "guider": [P(5), 0], "sampler": ["8", 0], "sigmas": [P(6), 0], "latent_image": [P(4), 1]}, X + 1160, y0 + 250, 260, 120, "采样")
    add(b + 8, "LTXVSeparateAVLatent", {"av_latent": [P(7), 0]}, X + 1460, y0, 240, 60, "分离音视频")
    add(b + 9, "VAEDecode", {"samples": [P(8), 0], "vae": ["3", 0]}, X + 1460, y0 + 100, 240, 50, "解码")
    add(b + 10, "ImageFromBatch", {"image": [P(9), 0], "batch_index": 0, "length": keep}, X + 1460, y0 + 190, 240, 80, f"取前{keep}帧")
    return [P(10), 0]

# ---- 方案 A: 单次整段 ----
muteA = 2 if a.default == "B" else 0; muteB = 2 if a.default == "A" else 0
ya = 0; gA = {"title": "A  单次整段生成 (动作最稳, 10秒约94积分)", "ids": []}
tail = branch(1000, ya, 0, vl(TOTAL), TOTAL, "A")
add(1090, "CreateVideo", {"images": tail, "audio": ["10", 2], "fps": 24.0}, 2560, ya, 240, 80, "A 合成视频")
add(1091, "SaveVideo", {"video": ["1090", 0], "filename_prefix": f"h3_{a.task}_single", "format": "mp4", "codec": "h264"}, 2560, ya + 120, 300, 300, "A 保存")
gA["ids"] = [i for i in nodes if 1000 <= i < 1100]
# ---- 方案 B: 5秒分段 ----
yb = 520; n = math.ceil(TOTAL / SEG); tailb = None
for k in range(n):
    t = branch(2000 + 100 * k, yb + 420 * k, k * SEG, vl(SEG + 3), min(SEG, TOTAL - k * SEG), f"B{k+1}")
    if tailb is None: tailb = t
    else:
        bid = 2000 + 100 * k + 11
        add(bid, "ImageBatch", {"image1": tailb, "image2": t}, 2200, yb + 420 * k + 190, 220, 60, f"拼接到第{k+1}段"); tailb = [str(bid), 0]
yo = yb + 420 * n - 300
add(2990, "CreateVideo", {"images": tailb, "audio": ["10", 2], "fps": 24.0}, 2560, yo, 240, 80, "B 合成视频")
add(2991, "SaveVideo", {"video": ["2990", 0], "filename_prefix": f"h3_{a.task}_split", "format": "mp4", "codec": "h264"}, 2560, yo + 120, 300, 300, "B 保存")
gB = {"title": "B  5秒分段生成 (省积分: 10秒约65积分, 接缝取景可能轻微跳变)", "ids": [i for i in nodes if 2000 <= i < 3000]}
for i in nodes:
    if 1000 <= i < 2000: nodes[i]["mode"] = muteA
    if 2000 <= i < 3000: nodes[i]["mode"] = muteB
note = ("H3 人物替换/动作迁移 · 一张画布两套模式\n"
        "1) 切换模式: 选中 A 组或 B 组全部节点, 按 Ctrl+M 静音/取消静音, 同一时间只开一组(默认只开 B 分段)。\n"
        "2) 换素材: 改『人物图』『全长源视频』, 并把各 VHS 视频段里的视频改成同一个文件。\n"
        "3) 时长不是 10 秒: 单次(A)的 length/frame_load_cap 改为 17k+5 且>=总帧数(24fps); 分段(B)每段 skip_first_frames=121*段号, length=124, 取前121帧。\n"
        "4) 提示词: 在『H3 参考生成』里粘贴六段式提示词(<Video 1>/<Subject 1>/<Picture 1>), 一句话提示词不会换人。\n"
        "5) 动作迁移: 提示词写成『只借用动作』并加背景图(参考图2)。\n"
        "6) 需要 RunningHub/ComfyUI 已装 MiniMax H3 原生节点、VideoHelperSuite、comfyui_controlnet_aux。")
add(3000, "Note", {"text": note}, 0, -260, 710, 220, "使用说明")

# ---- 转 UI 格式 ----
ids = sorted(nodes); nid = {k: i + 1 for i, k in enumerate(ids)}
links = []; lid = 0; out_links = {k: {} for k in ids}; in_info = {}
for k in ids:
    nd = nodes[k]; wn, outs = S[nd["class_type"]]; ins = []
    for name, v in nd["inputs"].items():
        if isinstance(v, list):
            lid += 1; src = int(v[0]); slot = v[1]
            ty = S[nodes[src]["class_type"]][1][slot][1]
            links.append([lid, nid[src], slot, nid[k], len(ins), ty]); out_links[src].setdefault(slot, []).append(lid)
            ins.append({"name": name, "type": ty, "link": lid})
    nd["_ins"] = ins
ui = []
for k in ids:
    nd = nodes[k]; cls = nd["class_type"]; wn, outs = S[cls]
    if cls == "VHS_LoadVideo":
        q = nd["inputs"]
        wv = {"video": a.video, "force_rate": q["force_rate"], "force_size": "Disabled", "custom_width": q["custom_width"], "custom_height": q["custom_height"],
              "frame_load_cap": q["frame_load_cap"], "skip_first_frames": q["skip_first_frames"], "select_every_nth": q["select_every_nth"], "format": q["format"],
              "choose video to upload": "image", "videopreview": {"hidden": False, "paused": False, "params": {"filename": a.video, "type": "input", "format": "video/mp4", "force_rate": 24,
              "frame_load_cap": q["frame_load_cap"], "skip_first_frames": q["skip_first_frames"], "select_every_nth": 1}}}
    else:
        wv = []
        for w in wn:
            wv.append("image" if w == "_upload" else ("fixed" if w == "_cag" else nd["inputs"][w]))
    node = {"id": nid[k], "type": cls, "pos": nd["pos"], "size": nd["size"], "flags": {}, "order": 0, "mode": nd["mode"],
            "inputs": nd["_ins"], "outputs": [{"name": n_, "type": t_, "links": out_links[k].get(i, []) or None, "slot_index": i} for i, (n_, t_) in enumerate(outs)],
            "properties": {"Node name for S&R": cls}, "widgets_values": wv}
    if nd["title"]: node["title"] = nd["title"]
    if cls == "Note": node["color"] = "#432"; node["bgcolor"] = "#653"
    ui.append(node)
groups = []
for g_, col in ((gA, "#3f789e"), (gB, "#8A8")):
    xs = [nodes[i]["pos"][0] for i in g_["ids"]] + [nodes[i]["pos"][0] + nodes[i]["size"][0] for i in g_["ids"]] + [2560, 2860]
    ys = [nodes[i]["pos"][1] for i in g_["ids"]]; ye = [nodes[i]["pos"][1] + nodes[i]["size"][1] for i in g_["ids"]]
    gx0 = 760; gy0 = min(ys) - 60; gx1 = 2900; gy1 = max(ye + [nodes[g_["ids"][-1]]["pos"][1] + 460]) + 40
    groups.append({"id": len(groups) + 1, "title": g_["title"], "bounding": [gx0, gy0, gx1 - gx0, gy1 - gy0], "color": col, "font_size": 24, "flags": {}})
wf = {"last_node_id": max(nid.values()), "last_link_id": lid, "nodes": ui, "links": links, "groups": groups, "config": {}, "extra": {"frontendVersion": "1.x"}, "version": 0.4}
json.dump(wf, open(a.o, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"节点 {len(ui)} 连线 {len(links)} 分组 {len(groups)} -> {a.o}; 默认启用 {a.default}")
