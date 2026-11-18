import json, os, subprocess, sys, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
H="https://www.runninghub.ai"; K=os.environ["RH_KEY"]
def up(p):
    o=subprocess.run(["curl","-s","-H",f"Authorization: Bearer {K}","-F",f"file=@{p}",H+"/openapi/v2/media/upload/binary"],capture_output=True,text=True).stdout
    return json.loads(o)["data"]["fileName"]
vid,img=sys.argv[1],sys.argv[2]; PROMPT=open(sys.argv[3],encoding="utf-8").read().strip()
STEPS=int(os.environ.get("STEPS","4")); LORA=os.environ.get("LORA","minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors")
W=int(os.environ.get("W","768")); Hh=int(os.environ.get("H","1024")); LEN=int(os.environ.get("LEN","141")); SCHED=os.environ.get("SCHED","beta")
g={
"1":{"class_type":"UNETLoader","inputs":{"unet_name":"minimax_h3_ref2va_pruned_int8_convrot.safetensors","weight_dtype":"default"}},
"2":{"class_type":"CLIPLoader","inputs":{"clip_name":"qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors","type":"minimax","device":"default"}},
"3":{"class_type":"VAELoader","inputs":{"vae_name":"minimax_h3_video_vae_fp16.safetensors"}},
"4":{"class_type":"VAELoader","inputs":{"vae_name":"minimax_h3_audio_vae_fp32.safetensors"}},
"5":{"class_type":"LoraLoaderModelOnly","inputs":{"model":["1",0],"lora_name":LORA,"strength_model":1.0}},
"6":{"class_type":"MiniMaxH3SigmaShift","inputs":{"model":["5",0],"shift_video":12.0,"shift_audio":3.0}},
"10":{"class_type":"VHS_LoadVideo","inputs":{"video":up(vid),"force_rate":24,"custom_width":0,"custom_height":0,"frame_load_cap":LEN,"skip_first_frames":0,"select_every_nth":1,"format":"AnimateDiff"}},
"11":{"class_type":"LoadImage","inputs":{"image":up(img)}},
"12":{"class_type":"MiniMaxH3ReferenceToVideo","inputs":{"clip":["2",0],"vae":["3",0],"audio_vae":["4",0],"prompt":PROMPT,"width":W,"height":Hh,"length":LEN,"ref_image_size":"match",
  "ref_images.ref_image_0":["11",0],"ref_videos.ref_video_0":["10",0],"ref_video_audios.ref_video_audio_0":["10",2]}},
"13":{"class_type":"RandomNoise","inputs":{"noise_seed":int(os.environ.get("SEED","42"))}},
"14":{"class_type":"BasicGuider","inputs":{"model":["6",0],"conditioning":["12",0]}},
"15":{"class_type":"KSamplerSelect","inputs":{"sampler_name":"euler"}},
"16":{"class_type":"BasicScheduler","inputs":{"model":["6",0],"scheduler":SCHED,"steps":STEPS,"denoise":1.0}},
"17":{"class_type":"SamplerCustomAdvanced","inputs":{"noise":["13",0],"guider":["14",0],"sampler":["15",0],"sigmas":["16",0],"latent_image":["12",1]}},
"18":{"class_type":"LTXVSeparateAVLatent","inputs":{"av_latent":["17",0]}},
"19":{"class_type":"VAEDecode","inputs":{"samples":["18",0],"vae":["3",0]}},
"20":{"class_type":"LTXVAudioVAEDecode","inputs":{"samples":["18",1],"audio_vae":["4",0]}},
"21":{"class_type":"CreateVideo","inputs":{"images":["19",0],"audio":["20",0],"fps":24.0}},
"22":{"class_type":"SaveVideo","inputs":{"video":["21",0],"filename_prefix":"native/h3","format":"mp4","codec":"h264"}},
}


if os.environ.get("OPT")=="1":
    g["40"]={"class_type":"VHS_LoadVideo","inputs":{"video":g["10"]["inputs"]["video"],"force_rate":2,"custom_width":288,"custom_height":512,"frame_load_cap":12,"skip_first_frames":0,"select_every_nth":1,"format":"AnimateDiff"}}
    g["41"]={"class_type":"PrimitiveStringMultiline","inputs":{"value":'你是视频编辑提示词撰写助手。根据输入的源视频帧(视频1)、人物参考图(图1)和用户的一句话指令，输出 MiniMax-H3 的结构化编辑提示词。必须严格使用下面示例的六段式格式(subject_definitions / summary / retention_analysis / detailed_description / overall_soundscape / non_diegetic_music)，用 <Video 1>、<Subject 1>、<Picture 1> 指代素材；准确描述视频1里被替换的人物与场景，以及图1人物的发型、服饰、配饰；动作、机位、场景、灯光与音轨一律沿用视频1。只输出提示词本身，不要解释。\n\n示例(仅学格式，内容以实际素材为准)：\nsubject_definitions:\n<Video 1> 是本次输入的源视频片段，包含一位坐在米色沙发上的长发深发女性，背景为黄色墙面。成片将把该源片中的女性主体替换为 <Subject 1>，其余场景、灯光、光位、色彩与背景全部严格沿用 <Video 1> 对应时刻。主体数量、出入画时机、动作、机位与剪辑节奏以 <Video 1> 为准；其余内容全部保留。\n<Subject 1> 是 <Picture 1> 中的女性主体，用于替换 <Video 1> 中的源片女性：年轻女性，面容精致，银白色长直发，身穿带有蓝色蝴蝶结装饰的白色蕾丝女仆风格比基尼，佩戴白色蕾丝颈圈与十字架项链；姿态、表情变化、视线与运动沿用 <Video 1> 对应时刻的源片女性。\n\nsummary:\nThe target video is an edited version of <Video 1>. 成片将源视频 <Video 1> 中的深发女性替换为 <Subject 1>（银发女仆装），主体表演与镜头变化沿用 <Video 1> 对应时刻。\n\nretention_analysis:\n<Video 1> (源视频，动作与剪辑结构): partially_preserved - 场景、灯光、机位与剪辑结构保留，源片女性主体的外观特征被替换。\n<Subject 1> ([Shot 1]): fully_preserved - 银白色长直发、白色蕾丝比基尼、蓝色蝴蝶结装饰及颈圈配饰完整保留。\n\ndetailed_description:\n[Shot 1] 画面呈现 <Subject 1> 坐在室内米色沙发上，背景为明亮的黄色墙面。角色的脸部身份、发型、服装与配饰依照主体定义；姿态、表情、视线、位置、遮挡、出入画与运动沿用 <Video 1> 对应时刻。头发与衣物随动作自然变化。场景、灯光、构图、机位与剪辑结构沿用 <Video 1> 对应时刻。\n\noverall_soundscape:\n沿用 <Video 1> 的原有音轨。\n\nnon_diegetic_music:\n沿用 <Video 1> 的原有配乐。'}}
    g["42"]={"class_type":"TextGenerateV2","inputs":{"clip":["2",0],"prompt":"用户指令："+open(os.environ.get("INSTR","instr.txt"),encoding="utf-8").read().strip(),"images.image1":["11",0],"videos.video1":["40",0],"max_length":1400,"sampling_mode":"off","system_prompt":["41",0]}}
    g["12"]["inputs"]["prompt"]=["42",0]
    g["43"]={"class_type":"PreviewAny","inputs":{"source":["42",0]}}
CS=float(os.environ.get("CSTR","0.8"))
g["30"]={"class_type":"ModelPatchLoader","inputs":{"name":os.environ.get("PATCH","minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors")}}
g["31"]={"class_type":"ImageScale","inputs":{"image":["10",0],"upscale_method":"bilinear","width":W,"height":Hh,"crop":"center"}}
g["32"]={"class_type":"DWPreprocessor","inputs":{"image":["31",0],"detect_hand":"enable","detect_body":"enable","detect_face":"enable","resolution":512,"bbox_detector":"yolox_l.onnx","pose_estimator":"dw-ll_ucoco_384.onnx"}}
g["33"]={"class_type":"MiniMaxH3FunControlNetApply","inputs":{"model":["6",0],"model_patch":["30",0],"vae":["3",0],"strength":CS,"control_video":["32",0]}}
g["14"]["inputs"]["model"]=["33",0]; g["16"]["inputs"]["model"]=["33",0]
json.dump(g,open("wf_api_native_ctrl.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
b={"apiKey":K,"workflow":json.dumps(g),"workflowId":"1904136902449209346"}
r=urllib.request.Request(H+"/task/openapi/create",json.dumps(b).encode(),{"Content-Type":"application/json"})
try: t=urllib.request.urlopen(r,timeout=120).read().decode()
except urllib.error.HTTPError as e: t=e.read().decode()
j=json.loads(t)
if j.get("code")==0: print("TASK",j["data"]["taskId"])
else:
    try:
        m=json.loads(j["msg"]); print(m["error"]["details"][:300])
        for k,v in m.get("node_errors",{}).items(): print(k,v["class_type"],[(e["type"],e["details"][:200]) for e in v["errors"]])
    except Exception: print(t[:800])
