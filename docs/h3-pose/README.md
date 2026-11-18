# H3 姿态锁：人物替换 / 动作迁移（2026-11-18 接入）

两条 RunningHub 视频工作流，和现有 H3 视频工作流走同一条路径（config.json 登记 → 上传 → 服务器自建图 →
`/task/openapi/create` → 轮询 → 结果 URL + 积分）：

| id | 用途 | 素材 |
|---|---|---|
| `h3_pose_replace` | 人物替换：保留源视频场景，只换人 | 源视频、人物图 |
| `h3_pose_transfer` | 动作迁移：人物在新场景里复现源视频动作 | 源视频、人物图、可选背景图（作 `<Picture 2>`） |

参数：`prompt`（六段式，必填）、`mode`（`split` 每 5 秒一段在同一工作流内拼接，省约 30% 积分 / `single` 整段一次）、
`duration`（源视频秒数，决定帧数和分段）、`width`/`height`（默认 640×1152）、`seed`（-1 随机）、`control_strength`（默认 0.8）。

链路：H3 Ref2VA int8 → Turbo 4 步 LoRA → SigmaShift 12/3 → Fun ControlNet（DWPose 姿态，0.8）→ ReferenceToVideo
（人物图 [+背景图] + 源视频 + 原音轨）→ euler/beta/4 步 → 解码 → CreateVideo 24fps → SaveVideo。
图由 `h3_pose_workflow.py` 生成，与 2026-11-17 实测图逐节点一致（`tests/test_h3_pose_workflow.py`）。

要点：
- 提示词必须六段式（subject_definitions / summary / retention_analysis / detailed_description / overall_soundscape /
  non_diegetic_music），用 `<Video 1>`/`<Subject 1>`/`<Picture 1>` 指代；一句话提示词不会换人。样例见 `prompts/`。
  在工作流内用 Qwen3-VL 自动写提示词试过、失败，所以提示词由调用方写好再提交。
- 生成帧数必须是 17k+5（代码自动处理）。积分 = 运行秒数 × 机型单价（Standard 0.17/秒）。
- `rh_workflow_id` 用 `1904136902449209346` 作为载体（create 接口必填且要有权限；提交的图会整份替换它）。

实测（RunningHub）：

| 日期 | 素材 | 模式 | 积分 | 备注 |
|---|---|---|---|---|
| 11-17 | CCH3 10 秒 640×1152 | single | 94.52 | 关节角度差 4.9° |
| 11-17 | 同上 | split | 65.28 | 4.1° |
| 11-17 | 同上，动作迁移+背景图 | split | 65.79 | 4.6° |
| 11-18 | CCH3 前 5 秒，经 server.py 路径，人物替换 | split | 43.52 | 接入验收，成片 640×1152 5 秒 |
| 11-18 | 同上，人物替换（独立 rh_run_h3_pose） | single | 46.24 | |
| 11-18 | 同上，动作迁移+背景图 | split | 51.51 | 背景为合成的简单红色厅堂 |

## 命令行（不经网站）

```
python tools/h3_pose/rh_run.py balance
python tools/h3_pose/rh_run.py h3 --task replace --mode split --video v.mp4 --person p.png --prompt prompts/六段式_人物替换_样例.txt
python tools/h3_pose/rh_run.py h3 --task transfer --mode single --video v.mp4 --person p.png --bg bg.png --prompt ...
python tools/h3_pose/rh_run.py app --webapp <webappId> --nodes nodes.json      # AI 应用；fieldValue 写 "@本地文件" 会自动上传
python tools/h3_pose/server_e2e.py h3_pose_replace v.mp4 p.png prompt.txt split 5   # 经 server.py 自身路径的付费验收
```

## RunningHub 接口（runninghub.ai，已验证）

- 上传 `POST /openapi/v2/media/upload/binary`，`Authorization: Bearer <key>`，multipart 字段 `file` → `data.fileName`
  （旧 `/task/openapi/upload` 会报 ApiKey verification failed）
- AI 应用 `POST /task/openapi/ai-app/run`（webappId, apiKey, nodeInfoList）
- 自定义工作流 `POST /task/openapi/create`（apiKey, workflowId, workflow=API 图 JSON 字符串）
- 状态 `/task/openapi/status`，结果 `/task/openapi/outputs`（fileUrl、chargedPoint），取消 `/task/openapi/cancel`，
  余额 `/uc/openapi/accountStatus`
- 并发上限 3（code 421 = 队列满）；轮询要容忍偶发 SSL 错误；提交在传输不确定时不能盲目重发（会重复扣费）。

## 密钥

不写进代码。`RUNNINGHUB_API_KEY_FILE` 指向的文件优先，否则用 `RUNNINGHUB_API_KEY`。
本机副本：`D:\JT\JT工作台\私密\RunningHub\RUNNINGHUB_API_KEY.txt`（git 忽略）；tools/h3_pose 下的脚本默认读它。
本机用户环境变量 `RUNNINGHUB_API_KEY` 里是另一把旧 key，对 runninghub.ai 报 `APIKEY_USER_NOT_FOUND`，所以文件优先。
生产服务器的 key 在服务进程环境里，本次没有改动。

## 其他文件

- `workflows/`：实测用的 API 图和可导入 ComfyUI/RunningHub 的画布（`*_画布_双模式.json`，A/B 两组用 Ctrl+M 切换）。
- `tools/h3_pose/h3_workflow.py`、`make_canvas.py`、`pose_score.py`、`motion_score.py`、`submit_h3_replace.py`：原始生成/打分脚本。
- `原始说明-2026-11-17.md`：原会话的说明和数据。

## 2026-11-18 积分偏差与腰部褶皱对照（付费 148.41 积分，同一份上传、同图、5 秒 split）

| 组 | 参考视频(<Video 1>) | 提交体 | 积分 | 结果 |
|---|---|---|---|---|
| A | 原始 720×1280 源帧 | 只含 apiKey/workflow/workflowId | 40.29 | 有原片腰部褶皱 |
| B | 同上 | 服务器体(instanceType 等) | 50.32 | 同上 |
| C | 缩放到 640×1152 后模糊 | 服务器体 | 29.92 | 褶皱减轻，但原片白色短裤形状和黑长发漏出来 |
| D | 只给 DWPose 骨架图 | 服务器体 | 27.88 | 腰部干净，但骨架线条被画进成片，不可用 |

- 积分差：参考视频用的是原始 720×1280 源帧（昨天的 5 秒素材 opt5.mp4 已预先缩到 640×1152/24fps）。
  参考视频缩到输出尺寸的 C/D 只要 28–30 积分，和昨天 21–34 一致。提交体字段 A/B 各一次，差在正常波动内，没定论。
  已改：默认 `ref_video="raw"` 现在用缩放后的帧（节点 n1）。改后的 raw 组合本身还没单独付费复测。
- 褶皱：H3 把 <Video 1> 的像素当内容参考，原片紧身短裤的褶皱被画成“皮肤皱褶”；薄纱礼服会放大这个问题。
  模糊/只给骨架两种办法都失败。没试过的方向：用分割把原人物区域抹成灰色再当参考视频；提示词里明确不保留 <Video 1> 的服装褶皱；换不透明服装。

### 第二轮（付费 116.28 积分）：参考视频缩放 / 抹人物 / 深度，人物替换 split 5 秒，同一提示词

| 组 | 参考视频 | 积分 | 关节角度差 | 腰部 |
|---|---|---|---|---|
| E_raw（现默认） | 缩放到 640×1152 的源帧 | 30.09 | 3.8° | 平整，原片短裤褶皱基本没了（模型画成红色内衣） |
| E_mask | 人物区域填灰（InspyrenetRembg+GrowMask） | 39.61 | 3.8° | 变差：画出了白色短裤，头发变成黑长直刘海 |
| E_depth | DepthAnythingV2 灰度深度 | 46.58 | 3.0° | 同 mask，白色短裤明显 |

- 原因：样例提示词的 subject_definitions 详细描述了源视频人物（黑长直刘海、白色紧身短裤）。看不到原人物像素时，模型就照文字把这些画到新人物身上。
- 结论：保留默认（缩放后的源帧）。mask/depth 只作实验选项；要用它们，提示词里不能描述源人物的服装和发型。
- 每种只跑了一次，积分和细节有随机波动。
