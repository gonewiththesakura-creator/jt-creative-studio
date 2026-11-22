"""Server-owned graph builder for Qwen 2.1 Macro 1536 Anime Stocking Physical Material Rendering (RunningHub API format).

Supports 6 material/color presets (backward-compatible IDs):
  - auto_preserve   : Auto-detect existing stockings in <image1>, preserve original color/pattern,
                      and upgrade surface into DSLR macro-photography real nylon knit weave.
  - 5d_mocha_nude   : Champagne/mocha nude pantyhose (liquid silk sheen).
  - 15d_milk_white  : Ivory milk-white core-spun tights (pearlescent fine knit).
  - 15d_aurora_black: Aurora sheer black core-spun pantyhose (micro-denier knit + peachy glow).
  - 25d_ash_gray    : Morandi smoke ash-gray pearl tights (shimmering micro-fiber granules).
  - 50d_velvet_black: Deep matte black velvet tights (dense microfiber velvet weave).

Supports 6 independent thickness (denier) options:
  - default : Keep original thickness (for auto_preserve) or material's natural default D-count.
  - 5d      : 5D ultra-sheer second-skin transparent nylon.
  - 15d     : 15D sheer core-spun nylon with crisp micro-weave and warm peachy skin glow.
  - 25d     : 25D semi-sheer dense knit nylon with clear micro-fiber granules.
  - 50d     : 50D semi-opaque velvet tights with subtle stretched knee warmth.
  - 80d     : 80D opaque thick matte velvet tights with rich microfiber texture.

Pipeline (V8.3 — Qwen 2.1 Macro 1536 + SegformerB2ClothesUltra Hole-Closed Leg/Stocking Mask):
  LoadImage("8") -> Qwen 2.1 Macro 1536 (UNETLoader + CLIPLoader + VAELoader + QwenImage21Cache
  + TextEncodeQwenImage21 + KSampler("18") + VAEDecode("480"))
  -> LayerMask: SegformerB2ClothesUltra (18-class pixel-wise semantic parser: ONLY left_leg,
     right_leg, pants = True; face/hair/upper_clothes/skirt/dress/arms/shoes = False)
  -> GrowMask(+24) deep morphological closing (fills 10-35px cel-shading crescent holes &
     knee-edge shadow bites) -> GrowMask(-25) net -1px inward edge guard
  -> ImageBlur(3, sigma=1.5) soft boundary feather
  -> ImageCompositeMasked(destination=["8", 0], source=["480", 0], resize_source=True)
  -> ImageBlend(light 0.55 / standard 0.85 / deep 1.00) -> SaveImage("91")
  Replaces GroundingDINO+SAM (which misfired full-body bounding boxes on certain 768x1360 poses)
  and eliminates V8.2's unclosed cel-shading spots caused by GrowMask(+4)/GrowMask(-7).
"""

CARRIER_WORKFLOW_ID = "1904136902449209346"

STOCKING_PRESETS = {
    "auto_preserve": {
        "label": "自动识别原丝袜·精细化",
        "default_thickness": "default",
        "use_captioner": False,
        "material_desc": (
            "严格保留<image1>腿部原有丝袜的颜色、花纹与款式不变，仅将其表面材质升级为真实单反微距摄影级的真实真人丝袜物理质感"
        ),
    },
    "5d_mocha_nude": {
        "label": "液态肉丝",
        "default_thickness": "5d",
        "use_captioner": False,
        "material_desc": (
            "替换为真实单反微距摄影级的香槟摩卡裸感肉丝连裤袜（champagne mocha nude pantyhose），"
            "受光面呈现如液态丝绸般的柔和各向异性水光高光膜与细腻暖粉透肤感"
        ),
    },
    "15d_milk_white": {
        "label": "奶白包芯丝",
        "default_thickness": "15d",
        "use_captioner": False,
        "material_desc": (
            "替换为真实单反微距摄影级的纯欲奶白色包芯丝连裤袜（ivory milk-white core-spun nylon pantyhose），"
            "呈现细腻的纵向微米级白丝针织纹理与温润珍珠白丝绸反光"
        ),
    },
    "15d_aurora_black": {
        "label": "极光黑丝",
        "default_thickness": "15d",
        "use_captioner": False,
        "material_desc": (
            "替换为真实单反微距摄影级的真实真人极光黑色包芯丝连裤袜（black core-spun nylon pantyhose），"
            "受光面带细腻丝绸各向异性漫反射微光，腿部边缘与阴影处丝袜纤维自然加密变深"
        ),
    },
    "25d_ash_gray": {
        "label": "烟灰珠光",
        "default_thickness": "25d",
        "use_captioner": False,
        "material_desc": (
            "替换为真实单反微距摄影级的莫兰迪烟灰色珠光包芯丝连裤袜（smoke ash-gray sheer pantyhose），"
            "表面布满高密度细碎银灰珠光纤维微粒与清晰细腻的针织质感"
        ),
    },
    "50d_velvet_black": {
        "label": "天鹅绒黑",
        "default_thickness": "50d",
        "use_captioner": False,
        "material_desc": (
            "替换为真实单反微距摄影级的深黑色哑光天鹅绒连裤袜（deep matte black velvet pantyhose），"
            "呈现浓郁深邃的哑光微绒纤维织物肌理与克制柔和的折痕漫反射"
        ),
    },
}

STOCKING_THICKNESSES = {
    "default": {
        "label": "默认",
        "prompt": "保持自然真实的对应厚薄与透肤度渐变",
    },
    "5d": {
        "label": "5D 超薄",
        "prompt": "5D极超薄蝉翼级透明质感，颗粒极细、透肤度极高，底层暖粉色真实肌肤几乎通透映出，仅在腿部轮廓边缘自然加深并泛起薄纱丝绸水光",
    },
    "15d": {
        "label": "15D 轻透",
        "prompt": "15D超薄轻透包芯丝质感，高密度微米级锦纶经纬编织细纹清晰可见，膝盖弯曲与大腿受压处自然透出底层温暖蜜桃粉肌肤，边缘与阴影处纤维自然加密变深",
    },
    "25d": {
        "label": "25D 半透",
        "prompt": "25D半透明细密针织质感，纤维颗粒更扎实清晰，中等透肤度，在大腿正面与膝盖拉伸受光处柔和透出底层暖粉肤色，其余部位饱满均匀",
    },
    "50d": {
        "label": "50D 微透",
        "prompt": "50D秋冬微透高密天鹅绒质感，细密哑光微绒纤维肌理厚实顺滑，仅在膝盖与最紧绷受光点隐约透出克制的暗暖肤色光晕",
    },
    "80d": {
        "label": "80D 厚绒",
        "prompt": "80D加厚不透肉高密哑光天鹅绒质感，织物纤维浓密饱满、表面呈现真实细腻的哑光微绒颗粒与立体腿部明暗折痕，完全不透底层肤色",
    },
}

# Retained for backward-compatible validation in server.py and tests.
DENOISE_OFFSETS = {
    "light": -0.08,
    "standard": 0.0,
    "deep": 0.07,
}

BLEND_FACTORS = {
    "light": 0.55,
    "standard": 0.85,
    "deep": 1.0,
}

STRENGTH_PROFILES = {
    "light": {
        "resolution": 1280,
        "steps": 20,
        "detail_desc": (
            "质感刻画克制自然、细腻柔和，在保留清透顺滑观感的同时呈现真实锦纶经纬微纹、柔和丝绸微光与自然透肤过渡"
        ),
    },
    "standard": {
        "resolution": 1536,
        "steps": 24,
        "detail_desc": (
            "不要画成平滑的动漫渐变涂色，必须清晰呈现真实丝袜的高密度微米级锦纶包芯丝经纬编织细纹与细腻颗粒感、"
            "真实的丝绸各向异性漫反射微光、膝盖弯曲与大腿受压处极细腻的自然织物拉伸纹路和底层真实暖粉肌肤透肤质感"
        ),
    },
    "deep": {
        "resolution": 1536,
        "steps": 28,
        "detail_desc": (
            "不要画成平滑的动漫渐变涂色，极致强化真实单反微距特写级的超清锦纶包芯丝经纬编织网眼、高密度微米级针织颗粒、"
            "立体细腻的丝绸各向异性高光与膝盖/大腿绷紧处的真实织物张力拉伸纹理及层次分明的透肤渐变"
        ),
    },
}

NEGATIVE_PROMPT = (
    "smooth anime gradient, flat cel shading, plastic shine, latex, fishnet, "
    "photorealistic face, 3d character, blurry"
)


def _compose_prompt(preset_id, thickness="default", denoise_level="standard", user_prompt=""):
    preset = STOCKING_PRESETS.get(preset_id) or STOCKING_PRESETS["auto_preserve"]
    thick_key = str(thickness or "default").strip()
    if thick_key not in STOCKING_THICKNESSES:
        thick_key = "default"
    effective_thick = preset["default_thickness"] if thick_key == "default" else thick_key
    thick_spec = STOCKING_THICKNESSES.get(effective_thick) or STOCKING_THICKNESSES["default"]
    profile = STRENGTH_PROFILES.get(str(denoise_level or "standard")) or STRENGTH_PROFILES["standard"]
    extra = str(user_prompt or "").strip()

    prompt = (
        "保持<image1>原本的二次元动漫插画画风、线条、人物五官、眼神、头发、服装、腿环、鞋袜、外描边和背景100%不变，"
        "严禁把人物、脸部或衣服变成3D或写实照片风格。"
        f"仅将<image1>中人物双腿丝袜表面{preset['material_desc']}。"
        f"厚度与透肤表现：{thick_spec['prompt']}。"
        f"{profile['detail_desc']}。"
    )
    if extra:
        prompt += f" 补充要求：{extra}"
    return prompt, profile


def build_graph(
    image_name,
    preset_id="auto_preserve",
    user_prompt="",
    protect_face=True,
    denoise_level="standard",
    seed=42,
    filename_prefix="JT_V8_Stocking",
    thickness="default",
):
    """Build the RunningHub API-format graph for Qwen 2.1 Macro 1536 stocking rendering.

    `protect_face` is accepted for backward compatibility with existing callers;
    Qwen 2.1 natively keeps 100% of non-stocking anime regions untouched.
    """
    _ = protect_face
    prompt, profile = _compose_prompt(preset_id, thickness=thickness, denoise_level=denoise_level, user_prompt=user_prompt)
    level = str(denoise_level or "standard")
    blend_factor = BLEND_FACTORS.get(level, BLEND_FACTORS["standard"])
    seed_int = abs(int(seed or 42))

    return {
        "8": {
            "class_type": "LoadImage",
            "inputs": {"image": str(image_name)},
        },
        "476": {
            "class_type": "UNETLoader",
            "inputs": {"weight_dtype": "default", "unet_name": "qwen_image_2.1_int8_convrot.safetensors"},
        },
        "477": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": "qwen3vl_8b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        },
        "478": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": "qwen_image_2.1_vae_bf16.safetensors"},
        },
        "483": {
            "class_type": "QwenImage21Cache",
            "inputs": {"dtype": "default", "model": ["476", 0], "device": "auto"},
        },
        "484": {
            "class_type": "TextEncodeQwenImage21",
            "inputs": {
                "images.image_1": ["8", 0],
                "prompt": prompt,
                "negative_prompt": NEGATIVE_PROMPT,
                "resolution": profile["resolution"],
                "clip": ["477", 0],
                "vae": ["478", 0],
            },
        },
        "18": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["483", 0],
                "positive": ["484", 0],
                "negative": ["484", 1],
                "latent_image": ["484", 2],
                "seed": seed_int,
                "steps": profile["steps"],
                "cfg": 1,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1,
            },
        },
        "480": {
            "class_type": "VAEDecode",
            "inputs": {"vae": ["478", 0], "samples": ["18", 0]},
        },
        # Pixel-wise 18-class SegformerB2ClothesUltra mask: strictly legs/stockings only
        # (face, hair, upper_clothes, skirt, dress, arms, shoes are mutually exclusive False classes).
        "70": {
            "class_type": "LayerMask: SegformerB2ClothesUltra",
            "inputs": {
                "image": ["8", 0],
                "face": False,
                "hair": False,
                "hat": False,
                "sunglass": False,
                "left_arm": False,
                "right_arm": False,
                "left_leg": True,
                "right_leg": True,
                "upper_clothes": False,
                "skirt": False,
                "pants": True,
                "dress": False,
                "belt": False,
                "shoe": False,
                "bag": False,
                "scarf": False,
                "detail_method": "VITMatte",
                "detail_erode": 6,
                "detail_dilate": 6,
                "black_point": 0.15,
                "white_point": 0.99,
                "process_detail": False,
                "device": "cuda",
                "max_megapixels": 2.0,
            },
        },
        # Deep morphological close (+24 then -25 = net -1px inward) eliminates 10-35px cel-shading
        # crescent holes & knee-edge shadow spots without expanding convex skirt/shorts/outer edges.
        "71": {
            "class_type": "GrowMask",
            "inputs": {"mask": ["70", 1], "expand": 24, "tapered_corners": True},
        },
        "63": {
            "class_type": "GrowMask",
            "inputs": {"mask": ["71", 0], "expand": -25, "tapered_corners": True},
        },
        "64": {
            "class_type": "MaskToImage",
            "inputs": {"mask": ["63", 0]},
        },
        "65": {
            "class_type": "ImageBlur",
            "inputs": {"image": ["64", 0], "blur_radius": 3, "sigma": 1.5},
        },
        "66": {
            "class_type": "ImageToMask",
            "inputs": {"image": ["65", 0], "channel": "red"},
        },
        "67": {
            "class_type": "ImageCompositeMasked",
            "inputs": {
                "destination": ["8", 0],
                "source": ["480", 0],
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
    }
