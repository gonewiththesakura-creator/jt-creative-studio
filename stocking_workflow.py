"""Server-owned graph builder for V7 Masked Anime Stocking Physical Material Rendering (RunningHub API format).

Supports 6 presets:
  - auto_preserve   : Auto-detect existing stockings via RH_Captioner, preserve original color/pattern,
                      and refine into micro-denier core-spun nylon knit + subsurface scattering.
  - 5d_mocha_nude   : 5D ultra-sheer champagne/mocha nude pantyhose (low grain, liquid silk sheen).
  - 15d_milk_white  : 15D translucent milk-white core-spun tights (medium-fine longitudinal knit).
  - 15d_aurora_black: 15D sheer aurora black pantyhose (micro-mesh + warm peachy heel/knee glow).
  - 25d_ash_gray    : 25D morandi smoke ash-gray pearl tights (high-density shimmering micro-granules).
  - 50d_velvet_black: 50D deep black matte velvet tights (dense microfiber + subtle stretched glow).

Pipeline (V7 Plan B — Stocking-Only Masked Blend):
  LoadImage -> Z-Image Turbo + Tutu 8D Stockings LoRA -> easy imageColorMatch (AdaIN lock to source)
  -> GroundingDINO + SAM (sam_vit_b) stocking-only mask -> GrowMask(-5) inward erosion (protects garter/ink lines)
  -> ImageBlur(2) soft interior feather -> ImageCompositeMasked onto untouched original
  -> ImageBlend (light 0.45 / standard 0.72 / deep 0.95)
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

BLEND_FACTORS = {
    "light": 0.45,
    "standard": 0.72,
    "deep": 0.95,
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
    """Build the RunningHub API-format graph for V7 stocking-only masked physical material rendering.

    Non-stocking regions (face, eyes, clothes, garter belts, background) are 100% preserved
    from the original LoadImage via inward-eroded SAM masking + ImageCompositeMasked.
    `protect_face` is accepted for backward compatibility with existing callers.
    """
    _ = protect_face
    preset = STOCKING_PRESETS.get(preset_id) or STOCKING_PRESETS["auto_preserve"]
    level = str(denoise_level or "standard")
    offset = DENOISE_OFFSETS.get(level, 0.0)
    blend_factor = BLEND_FACTORS.get(level, BLEND_FACTORS["standard"])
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
        "440": {
            "class_type": "easy imageColorMatch",
            "inputs": {
                "save_prefix": "ComfyUI",
                "image_ref": ["8", 0],
                "method": "adain",
                "image_output": "Preview",
                "image_target": ["19", 0],
            },
        },
        "60": {
            "class_type": "GroundingDinoModelLoader (segment anything)",
            "inputs": {"model_name": "GroundingDINO_SwinT_OGC (694MB)"},
        },
        "61": {
            "class_type": "SAMModelLoader (segment anything)",
            "inputs": {"model_name": "sam_vit_b (375MB)"},
        },
        "62": {
            "class_type": "GroundingDinoSAMSegment (segment anything)",
            "inputs": {
                "prompt": "stockings, pantyhose, tights",
                "threshold": 0.32,
                "sam_model": ["61", 0],
                "grounding_dino_model": ["60", 0],
                "image": ["8", 0],
            },
        },
        # Pull mask 5px inward so garter belts, ink outlines, socks and skirt hems stay 100% untouched.
        "63": {
            "class_type": "GrowMask",
            "inputs": {"mask": ["62", 1], "expand": -5, "tapered_corners": True},
        },
        "64": {
            "class_type": "MaskToImage",
            "inputs": {"mask": ["63", 0]},
        },
        "65": {
            "class_type": "ImageBlur",
            "inputs": {"image": ["64", 0], "blur_radius": 2, "sigma": 1.2},
        },
        "66": {
            "class_type": "ImageToMask",
            "inputs": {"image": ["65", 0], "channel": "red"},
        },
        "67": {
            "class_type": "ImageCompositeMasked",
            "inputs": {
                "destination": ["8", 0],
                "source": ["440", 0],
                "x": 0,
                "y": 0,
                "resize_source": True,
                "mask": ["66", 0],
            },
        },
        "68": {
            "class_type": "ImageBlend",
            "inputs": {
                "image1": ["8", 0],
                "image2": ["67", 0],
                "blend_factor": blend_factor,
                "blend_mode": "normal",
            },
        },
        "91": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": str(filename_prefix), "images": ["68", 0]},
        },
    })
    return graph
