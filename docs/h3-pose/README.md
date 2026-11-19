# H3 姿态锁：人物替换 / 动作迁移（2026-11-18 接入）

视频页使用合并入口 `h3_pose`「MiniMax H3 · 人物替换 / 动作迁移（姿态锁）」。上传源视频和人物图，
「保留原视频背景」默认开启（人物替换）；关闭后为动作迁移，显示可选背景图，作为 `<Picture 2>`。
没有背景图时自动从人物图边缘生成背景板，仍作为 `<Picture 2>`。开启时背景图不上传、不提交。
旧入口隐藏但保留，历史草稿复用时映射到合并入口，并恢复对应开关。

补充说明可留空或只写一句话。服务端先提交 Qwen3-VL 描述任务，下载限 64 KiB 的文本，提取源人物、目标人物和场景，
再组合六段式提示词、落盘后提交 H3。完整且具体的六段式提示词原样使用；旧默认模板和 12 条通用内置预设仍走自动描述。
自动生成的完整提示词可在任务记录配置详情中查看。描述失败或人物描述为空时，不提交视频生成。

描述任务 Qwen3-VL-4B 实测约 **6.5 积分 / 38 秒**。TextGenerateV2 + H3 自带 32B 编码器只输出逗号，
约 46 积分 / 271 秒，不可用。描述任务与视频任务分开记录积分，最终费用为两者之和，轮询不重复累加。
会员视频额度仍只冻结一次，成功结算一次；描述失败按视频未生成退回会员次数，描述实际 RH 费用保留。
描述阶段重启采用保守策略：标记失败，不自动提交 H3；只通过描述任务号补查费用，不把文本当作视频结果。
描述失败但尚未返回金额时，以及重启后的缺失金额，由只读补查等待最多 600 秒；不会因此提交或重发视频任务。

旧工作流 ID（服务端仍支持）：

| id | 用途 | 素材 |
|---|---|---|
| `h3_pose_replace` | 人物替换：保留源视频场景，只换人 | 源视频、人物图 |
| `h3_pose_transfer` | 动作迁移：人物在新场景里复现源视频动作 | 源视频、人物图、可选背景图（作 `<Picture 2>`） |

合并入口参数：`prompt`（补充说明，可空）、`keep_background`（默认 true）、`mode`（`split` 每 5 秒一段在同一工作流内拼接，省约 30% 积分 / `single` 整段一次）、
`duration`（源视频秒数，决定帧数和分段）、`width`/`height`（默认 640×1152）、`seed`（-1 随机）、`control_strength`（默认 0.8）。

链路：H3 Ref2VA int8 → Turbo 4 步 LoRA → SigmaShift 12/3 → Fun ControlNet（DWPose 姿态，0.8）→ ReferenceToVideo
（人物图 [+背景图] + 源视频 + 原音轨）→ euler/beta/4 步 → 解码 → CreateVideo 24fps → SaveVideo。
图由 `h3_pose_workflow.py` 生成；服务端使用实测 `control_end=0.6`、`pose_face=True`，构图原有默认行为保留。

要点：
- 提示词必须六段式（subject_definitions / summary / retention_analysis / detailed_description / overall_soundscape /
  non_diegetic_music），用 `<Video 1>`/`<Subject 1>`/`<Picture 1>` 指代；一句话提示词不会换人。样例见 `prompts/`。
  现在由独立 Qwen3-VL-4B 描述任务生成具体人物描述，服务端组合完整提示词后提交。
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

## 2026-11-19 修复与付费验收（合并入口 `h3_pose`）

改动：两个入口合成 `h3_pose`（开关「保留原视频背景」）；服务端先跑 Qwen3-VL-4B 描述任务、填六段式模板再提交 H3
（生成的提示词存 `job['h3_prompt']`，任务详情里可见）；姿态锁只作用前 3 步（`CONTROL_END=0.6`）；动作迁移没传背景图时，
用人物图左侧 20% 竖条拉伸成背景板作 `<Picture 2>`（只靠提示词时背景仍是源视频房间）；提示词明写发型/发长/服装按 `<Picture 1>`
（不写时 10 秒 split 前段漏出源片长发）。

验收素材 `D:\CCH3\IMG_2616_h264.mp4`，经 `server.rh_run_h3_pose`（两段式真实提交，默认参数、随机种子），积分=描述+视频：

| 组 | 保留背景 | 人物图 | 背景图 | 时长/模式 | 积分 | 关节角度差 | 目测 |
|---|---|---|---|---|---|---|---|
| A1 | 开 | 白色背景下的精灵新娘 | — | 5 秒 | 6.97+31.28=38.25 | 18.4°（长袖遮肘，评分失效） | 整段换人、场景沿用、动作一致、无骨架线 |
| A2 | 开 | 中式红金刺绣婚纱肖像 | — | 10 秒 split | 7.48+57.80=65.28 | 3.8° | 两段都换人，但前段漏出源片长发（已修，见 A2b） |
| A2b | 开 | 同上（加发型句后） | — | 10 秒 split | 5.95+55.76=61.71 | 3.6° | 两段身份一致、发型对、无骨架线 |
| A3 | 关 | 中式红金刺绣婚纱肖像 | 红色厅堂 | 5 秒 | 7.14+31.45=38.59 | 4.3° | 背景换成厅堂、人物对、动作一致 |
| A4 | 关 | 红金象牙色精灵婚礼礼服-3 | 不传（背景板） | 5 秒 | 7.99+35.19=43.18 | 4.2° | 背景换成人物图白棚、人物对、动作一致 |

基线（11-17）：5 秒约 3.3°、10 秒 split 4.1°、single 4.9°。实验记录：姿态锁 end 1.0=5.2°、0.6=3.9°、0.4=12.4°（同提示词同种子 5 秒）。
