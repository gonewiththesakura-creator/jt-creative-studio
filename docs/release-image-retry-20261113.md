# 2026-11-13 图片误判"已失效"修复的发布登记

用户在修复完成后明确要求"上线"。发布候选为 `c941c6ee454000ab4bcf929664eb3968c0aa74ae`。本次授权用于正式发布该修复，不新增付费 canary，也不推送 GitHub。

## 修复内容

- 现象：云端任务在 RH 已成功、作品存在，创作台结果流却把 4 张新图显示为"图片已失效 / 原文件已过期或被清理"，并提示可"全部清除"。
- 根因：`frontend/accretion-layout.js` 把任何 `<img>` 加载错误都当作文件失效。`/api/rh-preview` 首次生成缓存要占媒体槽（每账号 2 个），同批 4 张同时加载时多余请求得到 `503 media capacity busy`。作品库缩略图同样被标 `data-expired`，其"清除"按钮会删除仍有效的记录。
- 修复：出错后串行探测，只有 404/410/415 才判失效并可清除；503/502/401/网络错误按退避重试，成功后重载；用尽后显示"图片暂时加载不出来 + 重新加载"，不计入可清除。服务端未改。

## 登记

另建 `reviewed_studio_image_retry_patch`，结构与 `reviewed_studio_bugfix_patch` 相同：固定完整部署路径集合及 runtime/frontend 摘要，全部部署字节必须与 `c941c6e` 一致；后续只允许发布器、README、tests、docs。原 feeadca 登记保留，其测试改为用 feeadca 自身的路径集合核对（c941c6e 只改名了两个哈希资源）。

| 核对对象 | 确切摘要 |
| --- | --- |
| native runtime（与线上 feeadca 相同） | `9e121b6714935d35dc99d29939a1c6aec2c728be0fb03434274bb989023dd679` |
| frontend（77 文件） | `ada987201e71b4e8091e85c9e6f6107711e2f827a730bfa012d6ff4fd1fd2afc` |
| 部署路径集合（221 路径） | `a5813ce2b53538c53f8c5b598685939f14687d10e26a402d67e044ca35994f07` |

与线上 `72d9d4d` 相比，部署内容只变 4 个路径：`static/app.html`、`static/app-manifest.json`、`static/assets/accretion-layout.b79eff64a241.js`、`static/assets/main.a81484f9b21f.js`。

这是确切候选的离线审查登记，不能表述为新的付费实证。发布只使用 `tools/deploy_realism_release.py --execute`，结果以 `REALISM_RELEASE_DEPLOY_OK`、线上 marker 及独立回读为准。
