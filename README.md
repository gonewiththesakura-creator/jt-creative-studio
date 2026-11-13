# JT 灵感工作台

## 当前状态（2026-11-13）

- 当前检出：`ui/studio-v2`；GitHub 远程已配置，本轮未推送。后台切页、RH 积分展示、图片编辑重做等 `72d9d4d` 已正式上线，221 文件独立回读一致。
- 最近一次线上只读核对（2026-11-13）：仍为 `72d9d4d`，服务 active。本次图片重试旧候选的发布中断在暂存 163 文件阶段，未备份/切换；221 个线上文件仍与 `72d9d4d` 一致。经核对无活跃发布、事务未进入切换后仅按 owner 清理遗留锁，保留事务证据。
- 图片误判失效修复：`c941c6e` 已加入繁忙/网络重试；复核发现 415 只表示预览格式/尺寸不可处理，不能证明原图丢失，已在 `ca39edc` 补上保护。只有 404/410 才允许按失效清除，415 及临时错误不允许误清。两项真实前端回归通过，用户已授权直接上线；新候选须经确切登记和正式完整测试门后发布，最终以线上 marker 与工作台进度为准。详见 [release-image-retry-20261113](docs/release-image-retry-20261113.md)。
- `de5c946` 第一次正式执行已通过完整测试门，但在暂存第 183 个文件时连接中断，备份/切换未开始，owner 解锁自动完成，221 线上文件仍与 `72d9d4d` 一致。发布器补充仅暂存阶段的主动轮换及全局最多两次断线重连：同身份/host pin、精确 owner、未准备事务和只读健康契约通过后，仅可重写当前不可变暂存文件；备份/排空/切换均不重放。中断根因未获服务器日志证实，不推定为固定文件数或时长限制。
- 已上线的上一轮修复包含后台慢加载时页签点击丢失、RH 积分/币费用记录与展示、提交不确定时的中文提示、发布断线清理，以及重新构建丢失作品库弹层的问题。详情见 [bugfix-20261112](docs/bugfix-20261112.md)。
- 本地测试结果与发布审核分开记录：每个业务候选必须完成对应审查登记和完整测试门；既有付费证据 pin、付费重试策略与生产任务数据保持原样。
- 线上入口：`https://studio.dreamapi.club/`，登录域名 `auth.dreamapi.club`。会员与运维说明见 [membership-operations](docs/membership-operations.md)。
- 正式发布仅使用 `tools/deploy_realism_release.py`；`--execute`、GitHub 推送和付费 canary 均需用户明确授权。构建时先运行对应业务 Builder，最后运行 `python tools/build_frontend.py`。
- 上一轮 `feeadca` 的独立离线审查登记及发布流程见 [release-bugfix-20261112](docs/release-bugfix-20261112.md)，实际成功版本为 `72d9d4d`；最终发布结果均以线上 marker 与工作台进度记录为准。

## 历史状态（2026-10-23）

- 开发分支：`fix/dreamapi-internal-service`，尚未配置远程上游。各提交是否已上线，以发布记录和线上核对为准。
- **线上版本：`2309164`**（2026-10-23 15:24 经正式发布器上线，220 个文件逐字节回读一致；服务器 `.release-current.json`
  记录同一提交，`--check-remote` 报告 `live == HEAD`）。包含吸积主题与指令坞布局、h3_edit_n 服务端建图合同、h3 时长上限 25 秒，
  以及低功耗黑洞与手机登录标题折行。说明见 [accretion-theme](docs/accretion-theme-20261022.md)、
  [paid-evidence-visual-only](docs/paid-evidence-visual-only-20261023.md)。
- 线上入口：`https://studio.dreamapi.club/`，登录域名 `auth.dreamapi.club`。会员、激活码与运维说明见 [membership-operations](docs/membership-operations.md)。
- 测试门：`run_release_tests()`（`tools/deploy_realism_release.py`）在本地已恢复为绿色。真实回归和待决定事项见 [test-gate-triage](docs/test-gate-triage-20261019.md)。
- 发布：正式发布器 `tools/deploy_realism_release.py` 已适配会员上线后的拓扑（面板只监听本机回环，公网 API 需登录）：
  空闲与忙状态经 SSH 走回环 release-drain，DreamAPI 就绪读重启后进程环境（只回传布尔值），公开字节走
  `https://studio.dreamapi.club` 的 App Shell 与哈希资源，并核对匿名访问被登录门挡住。说明见
  [release-post-login](docs/release-post-login-20261023.md)。其余按功能发布脚本多数仍按旧拓扑写，盘点前不要使用。
- 备份：定时备份、异地副本与恢复演练的脚本已在仓库中，**尚未部署到服务器**，部署步骤见 [backup-operations](docs/backup-operations.md)。

以下各节为历史快照，其中的分支、部署状态以上面和实时核对为准。

## App Shell 优化（2026-09-21，已部署）

当时的开发分支为 `feat/singularity-workbench`。统一 Shell、客户端路由、页面 Keep Alive、
黑洞常驻、画风拆包及静态资源缓存说明见 [性能交付文档](docs/app-shell-performance.md)。
新增构建的最后一步为 `python tools/build_frontend.py`；旧 Builder 仍是业务权威源。
用户追加上线及付费测试授权后，`962ece1` 已通过正式发布器上线。Image 2 单次真实测试
109 秒完成、864×1536；当前后端和前端资源摘要均绑定新证据。发布检查通过，浏览器验证
三页切换/前进后退无文档重载、黑洞单 Renderer。发布详情见性能交付文档的上线补充。
下方旧分支和部署信息是历史快照。

## GitHub 同步快照（2026-09-18）

最新 API 直连优化详见 [`docs/dreamapi-direct-transport.md`](docs/dreamapi-direct-transport.md)。默认服务器直连原 DreamAPI，保留 Image 2/2.5 与尺寸、质量选择；字符串错误原因丢失已修复，支持 URL 与 Base64 图片。最终运行代码 `dcbbb5e` 的 Image 2 单张真实验证成功（73.3 秒），证据见 `audit/dreamapi_direct_final_20260918/verification.json`。下方旧快照中“尚未修复”的错误解析问题已由本更新解决；不宣称所有上游断连或限流都已消失。

- 私有仓库：<https://github.com/gonewiththesakura-creator/jt-creative-studio>。
- 当前开发分支：`feat/four-realism-workflows-cold-style`。
- 最近已部署代码：`40bf6f1bf54dd4f359cc16070e4eaf7e7e6da820`；部署核验见 `audit/dreamapi_native_20260918/error-localization-deployment.json`。
- 已取消网站自行添加的 API / 云端生图小时与每日次数限制，保留并发保护、重复提交防护和任务恢复；常见失败原因已中文化。
- 最新部署回归记录为 55 个检查脚本、506 项 pytest 测试通过。这不代表中转站实时可用。
- 尚未修复：转发程序返回字符串形式的 `error` 时，后端可能丢失具体原因，把本地 429 误显示为上游限流；近期还出现连接中断。不要把已通过部署检查等同于这些问题已解决。
- 本仓库不包含 API Key、SSH 私钥、服务器登录凭据、运行任务账本及用户上传媒体；部署时需单独配置。

下方 2026-09-15 快照与交接文档保留作历史参考；涉及版本、远程仓库和发布状态时，以上述更新及当前代码为准。GitHub 同步不会自动部署生产网站。

这是项目的统一入口。当前完整交接、生产状态、架构、工作流、测试、发布、排障、安全边界和未完成事项，统一以 [`项目交接-2026-09-15.md`](项目交接-2026-09-15.md) 为准。

## 当前快照

| 项目 | 当前值 |
|---|---|
| 本地目录 | `D:\LAN-Share\lora\_work\comfy_panel` |
| 分支 | `feat/four-realism-workflows-cold-style` |
| 运行版本 | `e6067916d62f02ece22e8e42fca2d66cc6101d00` |
| 生产入口 | <http://8.210.125.65:8189> |
| 生产目录 | `/home/admin/comfy-panel` |
| 产品规模 | 4 个主要页面、10 种创作画风、21 个工作流 |
| Git remote | 未配置 |

2026-09-15 只读核对时，生产服务、工作站代理、双隧道和三个任务槽均正常；41 个正式发布文件与本地 `e606791` 逐字节一致。该健康检查不探测 DreamAPI 上游凭据是否仍有效，也不代表上游此刻一定能出图。

## 接手先看

1. 阅读 [`项目交接-2026-09-15.md`](项目交接-2026-09-15.md)。
2. 不要把旧文档中的“当前状态”当成现状。
3. 不要立即执行正式发布：当前 DreamAPI 真实 E2E 证据仍固定在 `f7c1798`，发布门会因 `e606791` 的运行载荷变化而失败关闭。
4. 不要读取、打印或提交 `tools/creds.json`、`tools/id_ed25519`、`PANEL_TOKEN.txt`、`.env*` 或 `panel_data/`。
5. 已取得供应商任务号的收费请求不得自动重提。

只读检查：

```powershell
git status --short --branch
git log -5 --oneline
curl.exe -fsS --max-time 15 http://8.210.125.65:8189/api/health
python -c "import tools.deploy_realism_release as d; print(d.validate_dreamapi_migration_e2e_manifest())"
```

## 判定优先级

1. 当前代码、配置和实时运行状态：行为事实。
2. `项目交接-2026-09-15.md`：当前唯一完整交接。
3. 当前测试与冻结审计清单：验证事实及其边界。
4. `项目交接-2026-09-13.md`、`项目审查-2026-09-13.md`：历史审查与修复记录。
5. `运维文档_远程控制面板.md`、`冷脸萌提示词生成器_RunningHubAPI_项目交接_2026-08-25.md`，以及后者配套的 `.docx/.spec.json`：早期历史资料。

## 权威入口

- 后端：`server.py`
- 工作流目录：`config.json`
- Windows 守护与双隧道：`comfy_watchdog.py`、`tools/start_comfy_watchdog.ps1`
- Linux 存活守护：`tools/panel_liveness_watchdog.py`、`deploy/comfy-panel-watchdog.service`、`deploy/comfy-panel-watchdog.timer`
- 预览资产构建器：`tools/build_preview_assets.py`
- 创作台构建器：`build_unified_three_styles.py`
- 真人化构建器：`build_realism_workbench.py`
- 视频构建器：`build_video_workbench.py`、`sources/video_business.js`
- 正式发布器：`tools/deploy_realism_release.py`
- 测试：`tests/`
- 冻结证据：`audit/`

生成页必须从构建源重建，禁止只手改 `static/*.html`。旧 `tools/deploy.py` 等入口已退休，正式发布只能使用交接文档指定的发布器。
