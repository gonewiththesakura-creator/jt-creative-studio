"""Server-owned graph builder for V6 Anime Stocking Physical Material Rendering (RunningHub API format).

Supports 6 presets:
  - auto_preserve   : Auto-detect existing stockings via RH_Captioner, preserve original color/pattern,
                      and refine into micro-denier core-spun nylon knit + subsurface scattering.
  - 5d_mocha_nude   : 5D ultra-sheer champagne/mocha nude pantyhose (low grain, liquid silk sheen).
  - 15d_milk_white  : 15D translucent milk-white core-spun tights (medium-fine longitudinal knit).
  - 15d_aurora_black: 15D sheer aurora black pantyhose (micro-mesh + warm peachy heel/knee glow).
  - 25d_ash_gray    : 25D morandi smoke ash-gray pearl tights (high-density shimmering micro-granules).
  - 50d_velvet_black: 50D deep black matte velvet tights (dense microfiber + subtle stretched glow).

Pipeline:
  LoadImage -> Z-Image Turbo + Tutu 8D Stockings LoRA (break flat shading)
  -> ImageScaleBy 1.35x -> miaomiaoRealskin_epsV13 (micro-denier knit grain)
  -> easy imageColorMatch (AdaIN lock to source anime palette)
  -> [Optional] FaceDetailer (waiIllustriousSDXL_v170 + NffaV1.3) to preserve 100% pure anime face
  -> SaveImage
"""

CARRIER_WORKFLOW_ID = "1904136902449209346"

STOCKING_PRESETS = {
    "auto_preserve": {
        "label": "自动识别原丝袜·精细化",
        "lora_strength": 0.45,
        "base_denoise": 0.34,
        "realskin_sampler": "dpmpp_2m_sde",
        "realskin_denoise": 0.22,
        "use_captioner": True,
        "z_prompt_prefix": (
            "tutujiguanghaisiv1, 保持原图二次元画风、人物五官、服装造型以及腿部原有丝袜的颜色、透明度与花纹款式完全不变，"
            "仅针对画面中的丝袜进行物理级材质精细化渲染：增强微米级包芯丝针织颗粒、丝绸各向异性柔光高光、膝盖与拉伸处的柔和透肤次表面散射光泽，以及鞋面镜面反光。"
        ),
        "realskin_prompt": (
            "masterpiece, best quality, absurdres, 8k, 2.5D semi-realistic anime illustration, "
            "preserve original stocking color and pattern, soft low-key warm lighting, "
            "(ultra-fine micro-denier core-spun nylon knit fabric grain on stockings:1.35), "
            "(delicate anisotropic silk sheen and subtle subsurface skin glow:1.25), NO fishnet"
        ),
    },
    "5d_mocha_nude": {
        "label": "5D 液态肉丝",
        "lora_strength": 0.55,
        "base_denoise": 0.42,
        "realskin_sampler": "dpmpp_2m",
        "realskin_denoise": 0.18,
        "use_captioner": False,
        "z_prompt_prefix": (
            "tutujiguanghaisiv1, 日系2.5D半写实二次元厚涂插画，柔和低明度暖调光影。"
            "保持原图人物五官、发型、服饰与构图不变，将腿部替换为【5D极超薄蝉翼级摩卡香槟色裸感肉丝】（ultra-sheer 5D champagne mocha nude pantyhose, second-skin liquid silk texture），"
            "颗粒密度极低，在受光面形成如液态香槟金丝绸般的各向异性水光高光膜，底层暖粉色肌肤近乎通透映出，NO fishnet。"
        ),
        "realskin_prompt": (
            "masterpiece, best quality, absurdres, 8k, 2.5D semi-realistic anime illustration, "
            "soft low-key warm lighting, (ultra-sheer 5D champagne mocha nude pantyhose:1.4), "
            "(second-skin liquid silk sheen:1.35), (low grain ultra-fine seamless nylon:1.3), "
            "warm peachy skin subsurface scattering, NO fishnet"
        ),
    },
    "15d_milk_white": {
        "label": "15D 奶白包芯丝",
        "lora_strength": 0.55,
        "base_denoise": 0.44,
        "realskin_sampler": "dpmpp_2m_sde",
        "realskin_denoise": 0.25,
        "use_captioner": False,
        "z_prompt_prefix": (
            "tutujiguanghaisiv1, 日系2.5D半写实二次元厚涂插画，柔和低明度暖调光影。"
            "保持原图人物五官、发型、服饰与构图不变，将腿部替换为【15D超薄半透明洛丽塔纯欲奶白色包芯丝连裤袜】（15D sheer milk-white core-spun nylon pantyhose, smooth fine-knit ivory white tights, NO fishnet），"
            "呈现出细腻的纵向微米级白丝针织拉丝光泽与珍珠白丝绸反光，膝盖与腿部紧绷处透出底层暖粉色肌肤次表面散射光泽。"
        ),
        "realskin_prompt": (
            "masterpiece, best quality, absurdres, 8k, 2.5D semi-realistic anime illustration, "
            "soft low-key warm lighting, (sheer 15D milk white pantyhose:1.4), "
            "(fine-knit translucent ivory white nylon tights with warm peachy skin peeking through:1.35), "
            "(fine fabric thread grain and pearlescent silk sheen:1.3), NO fishnet"
        ),
    },
    "15d_aurora_black": {
        "label": "15D 极光黑丝",
        "lora_strength": 0.72,
        "base_denoise": 0.44,
        "realskin_sampler": "dpmpp_2m_sde",
        "realskin_denoise": 0.24,
        "use_captioner": False,
        "z_prompt_prefix": (
            "tutujiguanghaisiv1, 日系2.5D半写实二次元厚涂插画，柔和低明度暖调光影。"
            "保持原图人物五官、发型、服饰与构图不变，将腿部替换为【15D超薄高透肤度黑色包芯丝连裤袜】（ultra-sheer 15D black core-spun pantyhose, NO fishnet），"
            "呈现出极其逼真纤毫毕现的微米级纵向包芯丝拉丝纹理、细密针织网眼与丝绸般柔和的各向异性高光，"
            "膝盖与大腿受光处透出底层温暖的蜜桃粉肌肤次表面散射光泽，腿部边缘凝聚为深邃的哑光黑丝绒阴影渐变。"
        ),
        "realskin_prompt": (
            "masterpiece, best quality, absurdres, 8k, 2.5D semi-realistic anime illustration, "
            "soft low-key warm lighting, (sheer black 15D core-spun pantyhose:1.35), "
            "(ultra-fine micro-denier nylon knit fabric grain:1.4), "
            "(soft warm peachy subsurface scattering on knees and legs:1.25), NO fishnet"
        ),
    },
    "25d_ash_gray": {
        "label": "25D 烟灰珠光",
        "lora_strength": 0.65,
        "base_denoise": 0.44,
        "realskin_sampler": "dpmpp_2m_sde",
        "realskin_denoise": 0.30,
        "use_captioner": False,
        "z_prompt_prefix": (
            "tutujiguanghaisiv1, 日系2.5D半写实二次元厚涂插画，柔和低明度暖调光影。"
            "保持原图人物五官、发型、服饰与构图不变，将腿部替换为【25D高颗粒密度莫兰迪烟灰色珠光包芯丝连裤袜】（25D smoke ash-gray sheer pantyhose with shimmering micro-fiber granules, NO fishnet），"
            "表面布满高密度细碎闪烁的银灰珠光纤维微粒与清晰的针织颗粒，半透明烟灰丝线底下透出暖粉色肌肤次表面散射。"
        ),
        "realskin_prompt": (
            "masterpiece, best quality, absurdres, 8k, 2.5D semi-realistic anime illustration, "
            "soft low-key warm lighting, (sheer 25D smoke ash-gray pantyhose:1.4), "
            "(high-density shimmering silver micro-fiber granules:1.4), "
            "(pronounced fine-knit nylon fabric grain texture:1.35), NO fishnet"
        ),
    },
    "50d_velvet_black": {
        "label": "50D 天鹅绒黑",
        "lora_strength": 0.68,
        "base_denoise": 0.44,
        "realskin_sampler": "dpmpp_2m",
        "realskin_denoise": 0.22,
        "use_captioner": False,
        "z_prompt_prefix": (
            "tutujiguanghaisiv1, 日系2.5D半写实二次元厚涂插画，柔和低明度暖调光影。"
            "保持原图人物五官、发型、服饰与构图不变，将腿部替换为【50D秋冬高密微透深黑色天鹅绒连裤袜】（50D semi-opaque deep black velvet pantyhose, dense matte microfiber, NO fishnet），"
            "呈现出浓郁深邃丝滑的纯黑哑光天鹅绒微绒质感，仅在膝盖与最紧绷受光点隐约透出克制的暗暖棕粉色透肤光晕。"
        ),
        "realskin_prompt": (
            "masterpiece, best quality, absurdres, 8k, 2.5D semi-realistic anime illustration, "
            "soft low-key warm lighting, (50D semi-opaque deep black velvet pantyhose:1.4), "
            "(dense matte microfiber velvet grain texture:1.35), "
            "(subtle warm skin glow only on taut stretched knees:1.25), NO fishnet"
        ),
    },
}

DENOISE_OFFSETS = {
    "light": -0.08,
    "standard": 0.0,
    "deep": 0.07,
}


def build_graph(
    image_name,
    preset_id="auto_preserve",
    user_prompt="",
    protect_face=True,
    denoise_level="standard",
    seed=42,
    filename_prefix="JT_V6_Stocking",
):
    """Build the RunningHub API-format graph for V6 stocking physical material rendering."""
    preset = STOCKING_PRESETS.get(preset_id) or STOCKING_PRESETS["auto_preserve"]
    offset = DENOISE_OFFSETS.get(str(denoise_level or "standard"), 0.0)
    z_denoise = round(max(0.20, min(0.60, preset["base_denoise"] + offset)), 2)
    extra = str(user_prompt or "").strip()
    z_prompt = preset["z_prompt_prefix"] + (f" 补充要求：{extra}" if extra else "")
    seed_int = abs(int(seed or 42))

    graph = {
        "8": {
            "class_type": "LoadImage",
            "inputs": {"image": str(image_name)},
        },
        "10": {
            "class_type": "UNETLoader",
            "inputs": {"weight_dtype": "default", "unet_name": "z_image_turbo_bf16.safetensors"},
        },
        "11": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "qwen_image", "device": "default"},
        },
        "12": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": "z_image_turbo-vae.safetensors"},
        },
        "13": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "lora_name": "Tutu's half-leg aurora black stockings_Zimg_V1.safetensors",
                "strength_model": preset["lora_strength"],
                "model": ["10", 0],
            },
        },
        "15": {
            "class_type": "VAEEncode",
            "inputs": {"pixels": ["8", 0], "vae": ["12", 0]},
        },
    }

    if preset["use_captioner"]:
        graph["14"] = {
            "class_type": "RH_Captioner",
            "inputs": {
                "prompt": "请用简洁的中文描述这张二次元插画的人物特征、姿势、服装，并重点准确识别腿部当前所穿丝袜或袜子的颜色、厚薄、透明度与花纹款式，不超过150字。",
                "ref_image": ["8", 0],
            },
        }
        graph["140"] = {
            "class_type": "easy promptConcat",
            "inputs": {
                "prompt1": z_prompt,
                "separator": " 原图特征：",
                "prompt2": ["14", 0],
            },
        }
        graph["16"] = {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": ["140", 0], "clip": ["11", 0]},
        }
    else:
        graph["16"] = {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": z_prompt, "clip": ["11", 0]},
        }

    graph.update({
        "17": {
            "class_type": "ConditioningZeroOut",
            "inputs": {"conditioning": ["16", 0]},
        },
        "18": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["13", 0],
                "positive": ["16", 0],
                "negative": ["17", 0],
                "latent_image": ["15", 0],
                "seed": seed_int,
                "steps": 12,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "beta",
                "denoise": z_denoise,
            },
        },
        "19": {
            "class_type": "VAEDecode",
            "inputs": {"vae": ["12", 0], "samples": ["18", 0]},
        },
        "29": {
            "class_type": "ImageScaleBy",
            "inputs": {"image": ["19", 0], "upscale_method": "lanczos", "scale_by": 1.35},
        },
        "20": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": "miaomiaoRealskin_epsV13.safetensors"},
        },
        "21": {
            "class_type": "VAEEncode",
            "inputs": {"pixels": ["29", 0], "vae": ["20", 2]},
        },
        "22": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": preset["realskin_prompt"], "clip": ["20", 1]},
        },
        "23": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "overexposed, too bright, harsh light, 3d realistic face, bad anatomy, deformed feet, fishnet, blurry",
                "clip": ["20", 1],
            },
        },
        "24": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["20", 0],
                "positive": ["22", 0],
                "negative": ["23", 0],
                "latent_image": ["21", 0],
                "seed": seed_int + 1,
                "steps": 18,
                "cfg": 3.5,
                "sampler_name": preset["realskin_sampler"],
                "scheduler": "karras",
                "denoise": preset["realskin_denoise"],
            },
        },
        "25": {
            "class_type": "VAEDecode",
            "inputs": {"vae": ["20", 2], "samples": ["24", 0]},
        },
        "440": {
            "class_type": "easy imageColorMatch",
            "inputs": {
                "save_prefix": "ComfyUI",
                "image_ref": ["8", 0],
                "method": "adain",
                "image_output": "Preview",
                "image_target": ["25", 0],
            },
        },
    })

    final_image_ref = ["440", 0]

    if protect_face:
        graph.update({
            "50": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {"ckpt_name": "waiIllustriousSDXL_v170.safetensors"},
            },
            "51": {
                "class_type": "LoraLoader",
                "inputs": {
                    "lora_name": "NffaV1.3-000018.safetensors",
                    "strength_model": 0.75,
                    "strength_clip": 1.0,
                    "model": ["50", 0],
                    "clip": ["50", 1],
                },
            },
            "52": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": "masterpiece, best quality, ultra detailed anime face, delicate 2.5D anime thick-paint shading, soft warm lighting",
                    "clip": ["51", 1],
                },
            },
            "53": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": "realistic 3d nose, photorealistic lips, ugly face, deformed eyes, bad anatomy, overexposed, lowres",
                    "clip": ["51", 1],
                },
            },
            "54": {
                "class_type": "UltralyticsDetectorProvider",
                "inputs": {"model_name": "bbox/face_yolov8m.pt"},
            },
            "55": {
                "class_type": "FaceDetailer",
                "inputs": {
                    "image": ["440", 0],
                    "model": ["51", 0],
                    "clip": ["51", 1],
                    "vae": ["50", 2],
                    "positive": ["52", 0],
                    "negative": ["53", 0],
                    "bbox_detector": ["54", 0],
                    "guide_size": 512,
                    "guide_size_for": True,
                    "max_size": 1024,
                    "seed": seed_int + 2,
                    "steps": 18,
                    "cfg": 5.0,
                    "sampler_name": "euler",
                    "scheduler": "karras",
                    "denoise": 0.42,
                    "feather": 15,
                    "noise_mask": True,
                    "force_inpaint": True,
                    "bbox_threshold": 0.4,
                    "bbox_dilation": 10,
                    "bbox_crop_factor": 3.2,
                    "sam_detection_hint": "center-1",
                    "sam_dilation": 0,
                    "sam_threshold": 0.93,
                    "sam_bbox_expansion": 0,
                    "sam_mask_hint_threshold": 0.7,
                    "sam_mask_hint_use_negative": "False",
                    "drop_size": 10,
                    "wildcard": "",
                    "cycle": 1,
                    "inpaint_model": False,
                    "noise_mask_feather": 20,
                    "tiled_encode": False,
                    "tiled_decode": False,
                },
            },
        })
        final_image_ref = ["55", 0]

    graph["91"] = {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": str(filename_prefix), "images": final_image_ref},
    }
    return graph
