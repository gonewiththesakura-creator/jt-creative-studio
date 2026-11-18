# 2026-11-18 RunningHub 新接口 + H3 姿态锁两工作流 发布登记

机主原话授权："行吧，发布，把密钥换成新的"。业务候选 `ea1f88a3f697f88501154de68bc32e10ec5db729`（`ui/studio-v2` 从线上 `a9baed3` 快进：100c8bb、afca345、ea1f88a）。不推送 GitHub。

## 内容
- 新运行模块 `h3_pose_workflow.py`；config.json 新增 `h3_pose_replace`、`h3_pose_transfer`（video 类，服务器自建图，`rh_run_h3_pose` 提交）。已钉住的 H3 提交函数、DreamAPI 路径未改。
- RH key：`RUNNINGHUB_API_KEY_FILE` 优先，否则 `RUNNINGHUB_API_KEY`；取结果接口 runninghub.cn → runninghub.ai。
- 前端字节与线上 ca39edc 相同。

## 登记
新增 `reviewed_rh_h3_pose_patch`，结构同 `reviewed_studio_image_retry_patch`：

| 核对对象 | 确切摘要 |
| --- | --- |
| native runtime | `cbd77b42e33b1412ef5089a3e7f4f8d37ae19e05481d854ebfef78b352812a75` |
| frontend（77 文件，与 ca39edc 相同） | `988d4b12bf45867dab7a6d8d8d22e38aa5c1c7a93db1e8e61ef4842de107a48a` |
| 部署路径集合（222，新增 h3_pose_workflow.py） | `252dc8cdf65fbb466579e2cf4a7255b268ae95c82cabc4936a8193736ff1bf7b` |

测试清单新增 `tests/test_h3_pose_workflow.py`，`RELEASE_TEST_INVENTORY_SHA256` 重新基线为 `97bd9a92…`（55 脚本 / 104 pytest）。历史 image_retry / feeadca 合同测试改用去掉 h3_pose_workflow.py 的历史路径集合核对。
登记阶段：`test_realism_deploy_contract.py` 192 项中定向 42 项及全文件 181 项（加新测试前）通过；`validate_native_dreamapi_evidence()` 返回空列表。

付费实测（发布前，经 server.py 自身函数）：realcomic AI 应用 5.44 积分；两条 H3 工作流多次成功，当前默认约 30 积分 / 5 秒 split。详见 `docs/h3-pose/README.md`。这是离线审查登记，不是新的 DreamAPI 付费 canary。
