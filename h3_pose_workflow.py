"""H3 pose-locked character replacement / motion transfer graphs (RunningHub API format).

Server-owned graph builder for two workflows registered in config.json:
  h3_pose_replace   -- keep the source scene, swap the person (Picture 1 = person)
  h3_pose_transfer  -- person (+ optional background image as Picture 2) re-performs the source motion

Chain: H3 Ref2VA int8 -> Turbo 4-step LoRA -> SigmaShift(12/3) -> Fun ControlNet (DWPose of the
source, strength 0.8) -> ReferenceToVideo(person, [background], source video + its audio)
-> euler/beta/4 steps/BasicGuider -> decode -> CreateVideo(24 fps, source audio) -> SaveVideo.

mode="single": whole clip in one generation.
mode="split":  one generation per ~5 s segment (121 kept frames), concatenated inside the same
               graph; about 30% fewer RunningHub points, a seam may show slight framing jumps.

Prompts must be the six-section form (subject_definitions / summary / retention_analysis /
detailed_description / overall_soundscape / non_diegetic_music) referring to <Video 1>,
<Subject 1>, <Picture 1>; a one-line prompt does not swap the person.

Measured 2026-11-17 on a 10 s 640x1152 clip: single 94.5 points, split 65.3 points,
mean joint-angle error 4-5 degrees. Generated frame counts must be 17k+5.
"""
import math
import os
import pathlib

FPS = 24
SEGMENT_FRAMES = 121  # ~5 s kept per split segment
# Any workflow id the key may run; the submitted graph replaces its content.
CARRIER_WORKFLOW_ID = "1904136902449209346"
UNET = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
TEXT_ENCODER = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
VIDEO_VAE = "minimax_h3_video_vae_fp16.safetensors"
AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"
TURBO_LORA = "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors"
FUN_CONTROLNET = "minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors"
# Pose lock (2026-11-19, 5 s CCH3, elf bride, same prompt/seed): end_percent 1.0 -> 5.2 deg, 0.6 -> 3.9 deg
# (applies to the first 3 of the 4 steps; sigmas 1.0/0.988/0.923/0.642), 0.4 -> 12.4 deg (motion breaks).
CONTROL_STRENGTH = 0.8
CONTROL_END = 0.6
POSE_FACE = True
# Transfer without a background image: the prompt alone ("use the person image's background") keeps the
# source room (measured 2026-11-19). A plate cut from the person image's own left edge, stretched to the
# output size, given as <Picture 2>, does switch the scene to the person image's background.
PLATE_FRACTION = 0.2


def load_rh_key(environ=None):
    """RunningHub key: file named by RUNNINGHUB_API_KEY_FILE first, else RUNNINGHUB_API_KEY.

    The file wins so a local machine can point at the current runninghub.ai key even when an
    older RUNNINGHUB_API_KEY is still set in the user environment for other tools.
    """
    environ = os.environ if environ is None else environ
    path = (environ.get("RUNNINGHUB_API_KEY_FILE") or "").strip()
    if path:
        try:
            key = pathlib.Path(path).read_text(encoding="utf-8").strip()
            if key:
                return key
        except OSError:
            pass
    return (environ.get("RUNNINGHUB_API_KEY") or "").strip()


def valid_length(frames):
    """Smallest H3 generation length (17k+5) covering ``frames``."""
    return 17 * math.ceil(max(int(frames) - 5, 0) / 17) + 5


def plan_segments(total_frames, mode, segment_frames=SEGMENT_FRAMES):
    """[(skip_first_frames, generated_length, kept_frames), ...]"""
    total_frames = int(total_frames)
    if total_frames < 1:
        raise ValueError("source video has no frames")
    if mode == "single":
        return [(0, valid_length(total_frames), total_frames)]
    if mode != "split":
        raise ValueError("mode must be single or split")
    count = math.ceil(total_frames / segment_frames)
    return [(i * segment_frames, valid_length(segment_frames + 3),
             min(segment_frames, total_frames - i * segment_frames)) for i in range(count)]


def build_graph(task, mode, video, person, prompts, total_frames, background=None,
                width=640, height=1152, seed=42, steps=4, control_strength=0.8,
                filename_prefix=None, ref_video="raw", ref_blur=21, control_start=0.0, control_end=1.0,
                pose_face=True, bg_plate=False):
    """Return the API-format graph. ``video``/``person``/``background`` are RunningHub fileNames.

    ``prompts`` is one six-section prompt or one per split segment.
    ``ref_video`` picks what the model sees as <Video 1>: "raw" = source frames scaled to the output
    size (default). Experimental, both failed on 2026-11-18: "blur" (still leaks the source's white
    shorts and long hair) and "pose" (the skeleton lines get painted into the result). "mask" (person greyed
    out) and "depth" (grey depth video) were tested 2026-11-18 with the sample replace prompt: both made the
    model paint the source's white shorts and long hair, because that prompt describes the source person's
    clothes; they would need a prompt that does not describe the source outfit. Audio is always
    the source track.
    """
    if ref_video not in ("raw", "blur", "pose", "mask", "depth"):
        raise ValueError("ref_video must be raw, blur, pose, mask or depth")
    if task not in ("replace", "transfer"):
        raise ValueError("task must be replace or transfer")
    if isinstance(prompts, str):
        prompts = [prompts]
    prompts = [str(p).strip() for p in prompts]
    if not prompts or not all(prompts):
        raise ValueError("prompt is required")
    segments = plan_segments(total_frames, mode)
    if len(prompts) not in (1, len(segments)):
        raise ValueError(f"need 1 prompt or one per segment ({len(segments)})")
    total_frames = int(total_frames)

    def load_video(skip, cap):
        return {"class_type": "VHS_LoadVideo", "inputs": {
            "video": video, "force_rate": FPS, "custom_width": 0, "custom_height": 0,
            "frame_load_cap": cap, "skip_first_frames": skip, "select_every_nth": 1,
            "format": "AnimateDiff"}}

    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": TEXT_ENCODER, "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VIDEO_VAE}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": AUDIO_VAE}},
        "5": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": TURBO_LORA, "strength_model": 1.0}},
        "6": {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": ["5", 0], "shift_video": 12.0, "shift_audio": 3.0}},
        "7": {"class_type": "LoadImage", "inputs": {"image": person}},
        "8": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "10": load_video(0, total_frames),  # full source: original audio track
        "30": {"class_type": "ModelPatchLoader", "inputs": {"name": FUN_CONTROLNET}},
    }
    second = None  # <Picture 2>
    if background:
        g["70"] = {"class_type": "LoadImage", "inputs": {"image": background}}
        second = ["70", 0]
    elif bg_plate and task == "transfer":
        strip = max(16, int(int(width) * PLATE_FRACTION))
        g["71"] = {"class_type": "ImageScale", "inputs": {"image": ["7", 0], "upscale_method": "bilinear",
                   "width": int(width), "height": int(height), "crop": "center"}}
        g["72"] = {"class_type": "ImageCrop", "inputs": {"image": ["71", 0], "width": strip, "height": int(height),
                   "x": 0, "y": 0}}
        g["73"] = {"class_type": "ImageScale", "inputs": {"image": ["72", 0], "upscale_method": "bilinear",
                   "width": int(width), "height": int(height), "crop": "disabled"}}
        second = ["73", 0]

    tail = None
    for i, (start, length, keep) in enumerate(segments):
        base = 100 * (i + 1)
        n = lambda k: str(base + k)  # noqa: E731
        g[n(0)] = load_video(start, length)
        g[n(1)] = {"class_type": "ImageScale", "inputs": {"image": [n(0), 0], "upscale_method": "bilinear",
                   "width": int(width), "height": int(height), "crop": "center"}}
        g[n(2)] = {"class_type": "DWPreprocessor", "inputs": {"image": [n(1), 0], "detect_hand": "enable",
                   "detect_body": "enable", "detect_face": "enable" if pose_face else "disable", "resolution": 512,
                   "bbox_detector": "yolox_l.onnx", "pose_estimator": "dw-ll_ucoco_384.onnx"}}
        g[n(3)] = {"class_type": "MiniMaxH3FunControlNetApply", "inputs": {"model": ["6", 0], "model_patch": ["30", 0],
                   "vae": ["3", 0], "strength": float(control_strength), "control_video": [n(2), 0]}}
        if (control_start, control_end) != (0.0, 1.0):  # only part of the denoising (see CONTROL_* notes)
            g[n(3)]["inputs"].update(start_percent=float(control_start), end_percent=float(control_end))
        ref_src = [n(1), 0]  # scaled to width x height: full 720x1280 source cost ~40-50 vs ~28-30 points per 5 s
        if ref_video == "blur":
            g[n(12)] = {"class_type": "ImageBlur", "inputs": {"image": [n(1), 0], "blur_radius": int(ref_blur),
                        "sigma": min(10.0, max(1.0, ref_blur / 2.0))}}
            ref_src = [n(12), 0]
        elif ref_video == "pose":
            ref_src = [n(2), 0]
        elif ref_video == "mask":  # background kept, person area filled with flat grey
            g[n(12)] = {"class_type": "InspyrenetRembg", "inputs": {"image": [n(1), 0], "torchscript_jit": "default"}}
            g[n(13)] = {"class_type": "GrowMask", "inputs": {"mask": [n(12), 1], "expand": 16, "tapered_corners": True}}
            g[n(14)] = {"class_type": "EmptyImage", "inputs": {"width": int(width), "height": int(height),
                        "batch_size": 1, "color": 0x808080}}
            g[n(15)] = {"class_type": "ImageCompositeMasked", "inputs": {"destination": [n(1), 0], "source": [n(14), 0],
                        "x": 0, "y": 0, "resize_source": False, "mask": [n(13), 0]}}
            ref_src = [n(15), 0]
        elif ref_video == "depth":  # grey depth video: body shape without clothing colour/texture
            g[n(12)] = {"class_type": "DepthAnythingV2Preprocessor", "inputs": {"image": [n(1), 0],
                        "ckpt_name": "depth_anything_v2_vitl.pth", "resolution": 512}}
            ref_src = [n(12), 0]
        ref = {"clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0],
               "prompt": prompts[i if len(prompts) > 1 else 0], "width": int(width), "height": int(height),
               "length": length, "ref_image_size": "match", "ref_images.ref_image_0": ["7", 0],
               "ref_videos.ref_video_0": ref_src, "ref_video_audios.ref_video_audio_0": [n(0), 2]}
        if second:
            ref["ref_images.ref_image_1"] = second
        g[n(4)] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": ref}
        g[n(5)] = {"class_type": "BasicGuider", "inputs": {"model": [n(3), 0], "conditioning": [n(4), 0]}}
        g[n(6)] = {"class_type": "BasicScheduler", "inputs": {"model": [n(3), 0], "scheduler": "beta",
                   "steps": int(steps), "denoise": 1.0}}
        g[n(7)] = {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": [n(5), 0],
                   "sampler": ["8", 0], "sigmas": [n(6), 0], "latent_image": [n(4), 1]}}
        g[n(8)] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [n(7), 0]}}
        g[n(9)] = {"class_type": "VAEDecode", "inputs": {"samples": [n(8), 0], "vae": ["3", 0]}}
        g[n(10)] = {"class_type": "ImageFromBatch", "inputs": {"image": [n(9), 0], "batch_index": 0, "length": keep}}
        if tail is None:
            tail = [n(10), 0]
        else:
            g[n(11)] = {"class_type": "ImageBatch", "inputs": {"image1": tail, "image2": [n(10), 0]}}
            tail = [n(11), 0]

    g["90"] = {"class_type": "CreateVideo", "inputs": {"images": tail, "audio": ["10", 2], "fps": float(FPS)}}
    g["91"] = {"class_type": "SaveVideo", "inputs": {"video": ["90", 0], "format": "mp4", "codec": "h264",
               "filename_prefix": filename_prefix or f"JT_H3_pose_{task}_{mode}"}}
    return g


# ---------------------------------------------------------------------------------------------
# Prompt optimisation (2026-11-19). H3 only swaps the person when the six-section prompt names the
# concrete hair / clothes / accessories of both the source person and the reference person; a generic
# template or one sentence leaves the source person in place. The original RunningHub app writes that
# prompt with a VLM first. Measured on RunningHub 2026-11-19:
#   * TextGenerateV2 on the H3 text encoder (qwen3vl_32b ... nvfp4) returns only commas and costs
#     ~46 points / 271 s -> unusable (this is why the 2026-11-17 in-graph attempt never swapped).
#   * AILab_QwenVL (ComfyUI-QwenVL) Qwen3-VL-4B-Instruct FP16, three short calls, keep_model_loaded
#     False: 38 s / 6.46 points, accurate Chinese descriptions. 8B: 57 s / 9.69 points, similar.
#     keep_model_loaded True loads one copy per node and runs out of VRAM.
# So a separate small "describe" task runs first; the server fills a fixed six-section template.
DESCRIBE_MODEL = "Qwen3-VL-4B-Instruct"
DESCRIBE_FILES = {"src": "h3desc_src", "target": "h3desc_target", "scene": "h3desc_scene"}
SIX_SECTION_KEYS = ("subject_definitions", "summary", "retention_analysis", "detailed_description",
                    "overall_soundscape", "non_diegetic_music")

_Q_SOURCE = ("这是一段竖屏视频按时间顺序抽取的几帧。请严格按下面格式输出三行中文，每行不超过70字，只写看得到的内容，不要输出其他文字：\n"
             "人物：性别与大致年龄、发型与发色、服装款式颜色与长短、鞋袜与配饰\n"
             "场景：所处地点、背景墙面与门窗、陈设、光线与色调\n"
             "镜头：景别（全身/中景/近景）、机位，以及人物在做什么动作")
_Q_TARGET = ("用一段中文详细描述这张图中人物的外观，用于让视频模型画出同一个人：性别与大致年龄、脸部特征与妆容、"
             "发型与发色、头饰；如有尖耳、纹身等特别特征要写出；服装的款式、颜色、材质、图案、长短与袖子；鞋袜；配饰。"
             "不描述背景和姿势。不超过160字，只输出描述本身。")
_Q_SCENE = "只描述这张图的背景场景，不描述人物：地点类型、墙面与地面、陈设、色调与光线。不超过80字，只输出描述本身。"


def build_describe_graph(video, person, total_frames, background=None, need_scene=False, frames=3):
    """Small RunningHub graph: Qwen3-VL describes the source clip, the person and (optionally) the scene.

    Outputs are .txt files named by DESCRIBE_FILES (``easy saveText``); parse with parse_descriptions().
    ``need_scene``: describe ``background`` if given, else the background of ``person``.
    """
    total_frames = max(int(total_frames), 1)
    frames = max(1, min(int(frames), total_frames))

    def ask(prompt, **media):
        node = {"class_type": "AILab_QwenVL", "inputs": {
            "model_name": DESCRIBE_MODEL, "quantization": "None (FP16)", "attention_mode": "auto",
            "preset_prompt": "🖼️ Detailed Description", "custom_prompt": prompt, "max_tokens": 320,
            "keep_model_loaded": False, "seed": 1}}
        node["inputs"].update(media)
        return node

    def save(src, name):
        return {"class_type": "easy saveText", "inputs": {"text": [src, 0], "output_file_path": "",
                "file_name": name, "file_extension": "txt", "overwrite": True}}

    g = {
        "7": {"class_type": "LoadImage", "inputs": {"image": person}},
        "20": {"class_type": "VHS_LoadVideo", "inputs": {
            "video": video, "force_rate": FPS, "custom_width": 0, "custom_height": 0, "frame_load_cap": frames,
            "skip_first_frames": 0, "select_every_nth": max(1, total_frames // frames), "format": "AnimateDiff"}},
        "21": {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["20", 0], "upscale_method": "bilinear",
               "megapixels": 0.3}},
        "22": {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["7", 0], "upscale_method": "bilinear",
               "megapixels": 0.6}},
        "40": ask(_Q_SOURCE, video=["21", 0]),
        "41": ask(_Q_TARGET, image=["22", 0]),
        "50": save("40", DESCRIBE_FILES["src"]),
        "51": save("41", DESCRIBE_FILES["target"]),
    }
    if need_scene:
        scene_src = ["22", 0]
        if background:
            g["70"] = {"class_type": "LoadImage", "inputs": {"image": background}}
            g["23"] = {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["70", 0],
                       "upscale_method": "bilinear", "megapixels": 0.3}}
            scene_src = ["23", 0]
        g["42"] = ask(_Q_SCENE, image=scene_src)
        g["52"] = save("42", DESCRIBE_FILES["scene"])
    return g


def _clean(text, limit=260):
    text = " ".join(str(text or "").replace("\r", "\n").split())
    for bad in ("<", ">"):
        text = text.replace(bad, "")  # never let the VLM forge <Video 1>/<Picture 1> tags
    return text.strip(" ，,。；;")[:limit]


def parse_descriptions(texts):
    """{output file name or DESCRIBE_FILES key: raw text} -> dict(person, scene, camera, target, new_scene)."""
    def pick(key):
        stem = DESCRIBE_FILES[key]
        for name, value in texts.items():
            if name == key or str(name).startswith(stem):
                return str(value or "")
        return ""
    src = pick("src")
    fields = {"person": "", "scene": "", "camera": ""}
    labels = {"人物": "person", "场景": "scene", "镜头": "camera"}
    for line in src.replace("\r", "\n").split("\n"):
        line = line.strip().lstrip("-*• ")
        for label, key in labels.items():
            if line.startswith(label):
                fields[key] = _clean(line[len(label):].lstrip("：: "), 120)
    if not any(fields.values()):
        fields["person"] = _clean(src, 200)
    fields["target"] = _clean(pick("target"), 260)
    fields["new_scene"] = _clean(pick("scene"), 140)
    return fields


def is_six_section(text):
    """True when the user already pasted a full six-section prompt (used as is, no describe task)."""
    text = str(text or "")
    return all(key + ":" in text or key + "：" in text for key in SIX_SECTION_KEYS[:4]) and "<Picture 1>" in text


def compose_prompt(task, desc, hint="", has_background=False):
    """Six-section prompt from parse_descriptions() output. task: replace (keep source scene) / transfer."""
    if task not in ("replace", "transfer"):
        raise ValueError("task must be replace or transfer")
    person = desc.get("person") or "一位人物"
    scene = desc.get("scene") or ""
    camera = desc.get("camera") or ""
    target = desc.get("target") or "外貌、发型、服装与配饰以 <Picture 1> 为准"
    hint = _clean(hint, 300)
    extra = ("补充要求：" + hint + "。") if hint else ""
    if task == "replace":
        src_line = "，".join(x for x in (person, scene and "场景为" + scene, camera) if x)
        return (
            "subject_definitions:\n"
            f"<Video 1> 是本次输入的源视频：{src_line}。成片将把 <Video 1> 中的这位人物替换为 <Subject 1>，场景、灯光、色调、"
            "背景与镜头全部严格沿用 <Video 1>；主体数量、动作、机位、节奏以 <Video 1> 为准。\n"
            f"<Subject 1> 是 <Picture 1> 中的人物主体，用于替换 <Video 1> 中的人物：{target}；姿态、表情变化、视线与动作沿用 "
            "<Video 1> 对应时刻的源片人物。\n\n"
            "summary:\n"
            "The target video is an edited version of <Video 1>. 成片将源视频 <Video 1> 中的人物替换为 <Subject 1>，从第一帧到"
            f"最后一帧都是 <Subject 1>，动作与镜头沿用 <Video 1> 对应时刻。{extra}\n\n"
            "retention_analysis:\n"
            "<Video 1> (源视频，动作与场景结构): partially_preserved - 场景、灯光、机位、动作节奏与音频保留；源片人物的外观"
            f"（{person}）全部被替换，不保留。\n"
            "<Subject 1> ([Shot 1]): fully_preserved - <Picture 1> 中人物的面容、发型、头饰、服装与配饰完整保留。\n\n"
            "detailed_description:\n"
            f"[Shot 1] 画面呈现 <Subject 1> 在 <Video 1> 的场景中{('（' + scene + '）') if scene else ''}。<Subject 1>：{target}。"
            # 2026-11-19: without this sentence the source's long hair leaked into the first seconds (10 s split).
            "<Subject 1> 的发型、发长、头饰与服装从第一帧到最后一帧都严格按 <Picture 1>，不沿用 <Video 1> 人物的发型、发长与服装。"
            "角色的面容身份、发型、服装与配饰依照主体定义；姿态、表情、视线、位置、手臂与身体动作沿用 <Video 1> 对应时刻，"
            "头发与衣物随动作自然变化。场景、灯光、构图、机位沿用 <Video 1> 对应时刻。\n\n"
            "overall_soundscape:\n沿用 <Video 1> 的原有音轨。\n\n"
            "non_diegetic_music:\n沿用 <Video 1> 的原有配乐。")
    new_scene = desc.get("new_scene") or ""
    if has_background:
        scene_def = f"<Scene 1> 是 <Picture 2> 的场景：{new_scene or '以 <Picture 2> 为准'}。"
        bg_rule = "背景只使用 <Picture 2>，不使用 <Picture 1> 的背景，也不使用 <Video 1> 的场景。"
    else:
        scene_def = f"<Scene 1> 是 <Picture 1> 中人物身后的背景：{new_scene or '以 <Picture 1> 的背景为准'}。"
        bg_rule = "背景使用 <Picture 1> 的背景，不使用 <Video 1> 的场景。"
    return (
        "subject_definitions:\n"
        f"<Video 1> 是动作参考视频：{person}{('，' + camera) if camera else ''}。成片只借用 <Video 1> 的人物动作、节奏、"
        "机位、景别与音轨，不使用其场景，也不使用其人物的外貌与服装。\n"
        f"<Subject 1> 是 <Picture 1> 中的人物主体：{target}。\n"
        f"{scene_def}\n\n"
        "summary:\n"
        f"成片是 <Subject 1> 在 <Scene 1> 中完成 <Video 1> 的动作，从第一帧到最后一帧都是 <Subject 1>，动作与节奏和 <Video 1> "
        f"完全一致，音轨沿用 <Video 1>；{bg_rule}{extra}\n\n"
        "retention_analysis:\n"
        f"<Video 1> (动作与音轨): fully_preserved - 肢体动作轨迹、节奏、表情变化逐帧保留；原场景{('（' + scene + '）') if scene else ''}"
        "与原人物外观不保留。\n"
        "<Subject 1> ([Shot 1]): fully_preserved - 面容、发型、头饰、服装与配饰完整保留。\n"
        "<Scene 1> ([Shot 1]): fully_preserved - 作为固定背景完整保留。\n\n"
        "detailed_description:\n"
        f"[Shot 1] 机位与景别沿用 <Video 1>{('（' + camera + '）') if camera else ''}，<Subject 1> 位于画面中，背后是 <Scene 1>"
        f"{('：' + new_scene) if new_scene else ''}。<Subject 1>：{target}。<Subject 1> 的发型、发长、头饰与服装从第一帧到最后一帧"
        "都严格按 <Picture 1>，不沿用 <Video 1> 人物的发型、发长与服装。逐帧复现 <Video 1> 人物的动作，表情与视线沿用 "
        "<Video 1> 对应时刻，头发与衣物随动作自然变化，人物与场景光影统一、透视一致。\n\n"
        "overall_soundscape:\n沿用 <Video 1> 的原始音轨。\n\n"
        "non_diegetic_music:\nnone")
