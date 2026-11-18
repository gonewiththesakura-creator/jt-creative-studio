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
                filename_prefix=None, ref_video="raw", ref_blur=21):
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
    if background:
        g["70"] = {"class_type": "LoadImage", "inputs": {"image": background}}

    tail = None
    for i, (start, length, keep) in enumerate(segments):
        base = 100 * (i + 1)
        n = lambda k: str(base + k)  # noqa: E731
        g[n(0)] = load_video(start, length)
        g[n(1)] = {"class_type": "ImageScale", "inputs": {"image": [n(0), 0], "upscale_method": "bilinear",
                   "width": int(width), "height": int(height), "crop": "center"}}
        g[n(2)] = {"class_type": "DWPreprocessor", "inputs": {"image": [n(1), 0], "detect_hand": "enable",
                   "detect_body": "enable", "detect_face": "enable", "resolution": 512,
                   "bbox_detector": "yolox_l.onnx", "pose_estimator": "dw-ll_ucoco_384.onnx"}}
        g[n(3)] = {"class_type": "MiniMaxH3FunControlNetApply", "inputs": {"model": ["6", 0], "model_patch": ["30", 0],
                   "vae": ["3", 0], "strength": float(control_strength), "control_video": [n(2), 0]}}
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
        if background:
            ref["ref_images.ref_image_1"] = ["70", 0]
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
