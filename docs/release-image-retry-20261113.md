# 2026-11-13 图片误判"已失效"修复的发布登记

用户在修复完成后明确要求"上线"，后又要求核对后直接上线。发布候选为 `ca39edc4d1c741762ae97a5379363036f9b1f084`。本次授权用于正式发布该修复，不新增付费 canary，也不推送 GitHub。

## 修复内容

- 现象：云端任务在 RH 已成功、作品存在，创作台结果流却把 4 张新图显示为"图片已失效 / 原文件已过期或被清理"，并提示可"全部清除"。
- 根因：`frontend/accretion-layout.js` 把任何 `<img>` 加载错误都当作文件失效。`/api/rh-preview` 首次生成缓存要占媒体槽（每账号 2 个），同批 4 张同时加载时多余请求得到 `503 media capacity busy`。作品库缩略图同样被标 `data-expired`，其"清除"按钮会删除仍有效的记录。
- 修复：出错后串行探测，只有 404/410 才判失效并可清除；503/502/401/网络错误按退避重试，成功后重载；用尽后显示"图片暂时加载不出来 + 重新加载"，不计入可清除。415 表示预览格式或尺寸不被支持，不证明原文件已失效，直接显示暂不可用，不反复探测，也不允许据此清除原记录。服务端未改。
- 原 `c941c6e` 将 415 也判为失效；实际回归证明 415 预览可以同时存在 HTTP 200、仍能下载的原图。`ca39edc` 修正这一分支，前台结果流与作品库均保留有效记录，并把暂不可用提示改为"尚未确认原文件失效"，避免无证据声称文件一定存在。

## 登记

本次尚未完成上线的 `reviewed_studio_image_retry_patch` 更新为审查后的 `ca39edc`：固定完整部署路径集合及 runtime/frontend 摘要，全部部署字节必须与该候选一致；后续只允许发布器、README、tests、docs。旧业务 `c941c6e` 及其登记提交 `00c38a2` 均不被当前规则接受，旧快照保留在 Git 历史中。原 Studio v2 与 feeadca 登记不变；历史 feeadca 测试仍使用 feeadca 自身路径集合核对（当前仅两个哈希资源改名）。

| 核对对象 | 确切摘要 |
| --- | --- |
| native runtime（与线上 feeadca 相同） | `9e121b6714935d35dc99d29939a1c6aec2c728be0fb03434274bb989023dd679` |
| frontend（77 文件） | `988d4b12bf45867dab7a6d8d8d22e38aa5c1c7a93db1e8e61ef4842de107a48a` |
| 部署路径集合（221 路径） | `b5008c42953306712bd05bbfb529c2c1ec62f658c5f9d11af8533679eb95bf14` |

与已核验的 `72d9d4d` 基线相比，部署内容只变 4 个当前路径：`static/app.html`、`static/app-manifest.json`、`static/assets/accretion-layout.c480da51d1a8.js`、`static/assets/main.1e3cca45d737.js`。

登记阶段验证：`studio_image_retry` 与历史 `studio_bugfix` 定向合同 **58 passed / 123 deselected**；独立按 Git 提交字节重新计算上述三个摘要均一致。当前规则接受完整 `ca39edc`，拒绝完整 `c941c6e` 与 `00c38a2`，`validate_native_dreamapi_evidence()` 返回空错误列表。此验证不代替正式完整测试门及上线回读。

这是确切候选的离线审查登记，不能表述为新的付费实证。发布只使用 `tools/deploy_realism_release.py --execute`，结果以 `REALISM_RELEASE_DEPLOY_OK`、线上 marker 及独立回读为准。

登记前定向验证：503 恢复和 415 有效原图保护两项真实前端回归通过；新候选及历史 bugfix 登记合同 58 项通过，包含完整旧候选 SHA 的拒绝、部署字节/路径漂移保护。完整正式测试门由发布器在执行时重新运行。
