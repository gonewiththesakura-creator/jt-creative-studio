# 2026-11-12 缺陷修复候选的发布登记

用户在修复完成后明确要求“上线”。发布候选为 `feeadcaa2dac1294bcddbbfe18e6c07beef5df5f`，更改说明见 [bugfix-20261112](bugfix-20261112.md)。本次授权用于正式发布该修复，不新增付费 canary，也不推送 GitHub。

## 独立离线审查

- 业务审查：RH POINT/COIN 只影响费用元数据及展示；未知提交不重提；原供应商提交、确认失败及退款条件、素材签发 TTL 保持。后台导航序列及失效保护、图片编辑原生草稿恢复和晚上传隔离均符合预期。
- 发布审查：断线时停止暂存；只在回滚结果明确时重连核对本事务 owner 后解锁，不恢复上传或切换；主机指纹与连接身份保持。
- 登记审查：另建 `reviewed_studio_bugfix_patch`，保留旧 Studio v2 指纹；固定完整部署路径集合及 runtime/frontend 摘要，全部部署字节必须与已审查提交一致。后续只允许指定发布器、README、tests 和 docs 的登记/验证改动；业务源即使漏重建也会被拒绝，重命名按删除/新增两侧检查。

| 核对对象 | 确切摘要 |
| --- | --- |
| native runtime | `9e121b6714935d35dc99d29939a1c6aec2c728be0fb03434274bb989023dd679` |
| frontend（77 文件） | `c8786fe06f441b28e79a1d67dc76fb8df93bca1123131cbf7571761b72dbf80b` |
| 部署路径集合（221 路径，排序逐行并含末尾 LF） | `e281316262e089267ad3864337c4287bdc1285f527e130a6492d42fb98533bd6` |
| 完整部署 payload（framed-v1） | `96647aca8ef0caba7594940d9186d9fe853883038a30d14c54c54dcd0d1da5cc` |

这是经过独立审查的确切候选登记，不能表述为新的付费实证或生产验收。原 canary manifest、原证据摘要、测试文件集合摘要均不变。

登记回归：定向 27 passed；完整 `tests/test_realism_deploy_contract.py` 为 150 passed（247.86 秒），包括旧 Studio v2 指纹、新 exact 候选及此前两项证据门。源码和测试均经另一代理只读复核，无必修项。正式发布器还会对提交后的完整候选运行整套发布门。

## 遗留锁恢复与发布顺序

发布前实时核对：线上 marker 仍 `955507c`；全部 221 个发布文件与该提交逐字节一致。旧事务 `20261112T163729Z-dddb3300163b4e6997bebf99b83324ff` 只有 7 个 stage 文件，backup 为空，无 phase/manifest/completed；锁目录及 owner 为非符号链接的正常条目、精确 owner 一致，无活跃发布进程；服务 active，重启排空未设，watchdog 状态正常。

据此使用既有 `release_release_lock` 做最终 owner 校验后只清理旧锁，原事务目录保留。随后正式 `--check-remote` 返回 `REMOTE_SELF_CHECK_OK`。

登记测试完成并提交后，仅使用 `tools/deploy_realism_release.py --execute`。该入口重新检查环境、运行完整发布门、固定被测 HEAD 和文件字节，再进行暂存、排空、备份、切换及验证。发布结果以 `REALISM_RELEASE_DEPLOY_OK`、线上 marker 和独立只读回读为准；若失败，不写成已上线。
