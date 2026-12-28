# Oryn 频道工作台 · 2.0.0 / 138 候选版

本版供 Apple Silicon、macOS 14 及以上本机复核。仅交付独立候选，不更新正式版，不发布视频。默认目录为用户资源库的 Application Support/Oryn Preview，复测请显式指定独立的 ORYN_WORKSPACE。应用拒绝 Hourglass Studio 正式路径。

## 频道与生产

- 先选画幅、声音、文案和视觉空间。新工作区可制作免费本机样片。配方中的系统语音按本机音色清单匹配，支持带地区后缀的名称。ElevenLabs 声线 ID 填入配方，配音 API Key 与数字人 Creative Token 分别存入设置页的本机钥匙串。VidMuse 登录状态由用户主动检查。
- 若只想使用 API 生成动效，可以先在配方中选择 API 直连，也可以先在设置里选择服务商并点击「仅存服务与密钥」。模型 ID 等字段尚未填齐时，服务保留在当前内存草稿中。回到频道配方补齐并点击「保存配方」，重启后才能沿用。写稿可保留原稿或 CLI。手排时不重写台词，动效引擎可跟随原写稿引擎或单独选择。本机模板只提供有限图形。
- 导入监控 JSON 时，标题和正文中的多段换行分别折叠为空格，每个有效对象对应一个选题。纯文本仍按行拆分。
- 「开启 4 条连产」按当前顺序跳过同一工作区中已待审及已确认的同名题。按规范化标题处理，不做内容语义比对。可选择仅本次重做。手动排镜与免费样片是显式单条请求。系统不从旧订单续做。常规批次、单片制作与单镜返工共享工作区互斥锁。
- 外部服务可能收费。生成任务有界重试，服务持续明确返回 pending 至截止时仍可能重提。获取状态断网时优先查询原任务，已成功生成的结果只重试下载，不会因本地画检再下单。终止级鉴权和余额错误停批。在途请求可能已经计费。断网、超时与媒体失败可能触发画面替补。
- 审片可修改所选镜头的画面说明。换板、返工保留旧片和原声。MP4 及剪映草稿只能导出到库外，整体移动草稿后可在设置中重新关联。剪映专业版客户端兼容性仍待验证。

## 离线迁移和退出

只对已停机、已备份的独立 132 克隆执行。先校验影片与数据库快照，保留原件以及整个旧版本。命令为 `/usr/bin/python3 -IB executor/pipeline.py "/绝对路径/独立克隆" --project tech`。保存命令输出中的 warnings，核对只读历史片、选中频道、声线、时长和主持人。所有旧项目的可提取配方放在 OrynArchive-132/ChannelRecipes-132.json，主频道落在 ChannelRecipes.json，已有新配方不会被替换。无法唯一还原的声线或照片应由使用者核对。设置中选择已迁移副本，下次启动生效。显式 ORYN_WORKSPACE 优先于此开关。要退出试用，恢复预览工作区并保留独立副本。不要把两套数据库相互覆盖。

## 开发及隔离复核

构建使用 Swift 编译器、系统 Python、codesign、仅链接系统库的 arm64 ffmpeg 和 ffprobe、独立 arm64 CPython 3.11。解释器须内建 SQLite、SSL、zlib、ctypes 和 audioop。可用 ORYN_RUNTIME_SOURCE 指向该 Python 安装根目录，或使用 uv 的默认安装。应用包含独立运行时、工具许可说明和来源与包内指纹。代码采用本机临时签名。分发前另行核对签名、公证与对应源码授权。以下命令在新解压的源码根目录执行，测试目录必须独立。图形与音频实测需要已登录的本机图形环境，复现基准样片需有婷婷音色。

~~~sh
set -eu
scratch="$(mktemp -d /private/tmp/oryn138.XXXXXXXX)"
/usr/bin/python3 -IB build.py 138 "$scratch/Candidate"
app="$scratch/Candidate/Oryn.app"
codesign --verify --strict --deep "$app"
export ORYN_ISOLATED_PATH=1
for script in test_store test_lifecycle137 test_providers test_cloud137 test_direct
do
    /usr/bin/python3 -IB "tests/$script.py"
done
/bin/bash tests/round2.sh "$scratch/round2" "$app"
/usr/bin/python3 -IB tests/round2_batch.py "$app" "$scratch/round2/root" "$scratch/round2-batches"
/usr/bin/python3 -IB tests/verify_package137.py "$app"
/usr/bin/python3 -IB tests/gates.py "$app"
/usr/bin/python3 -IB tests/test_regressions137.py "$app"
/usr/bin/python3 -IB tests/batch_faults.py "$app/Contents/Resources"
/usr/bin/python3 -IB tests/test_runtime.py "$app" --movie
/usr/bin/python3 -IB tests/test_worker.py "$app" "$scratch/metrics.json"
/usr/bin/python3 -IB tests/test_direct.py --candidate "$app" "$scratch/interface"
/usr/bin/python3 -IB tests/real.py 4 "$app" "$scratch/mixed/root" "$scratch/mixed"
/usr/bin/python3 -IB tests/endurance.py "$app" "$scratch/collection"
/usr/bin/python3 -IB tests/test_portrait137.py "$app/Contents/Resources" "$scratch/portrait"
/bin/bash tests/open_box.sh "$scratch/box" "$app" "$scratch/modules"
/bin/bash tests/channel_flow137.sh "$scratch/flow" "$app" "$scratch/modules"
~~~

测试仅连接本机回环模拟接口或使用合成响应。UI 测试编译独立检查程序，输入空白 HOME 与临时钥匙串。工作区路径和 CLI 搜索的隔离为两个独立选项，测试要显式指定仅含测试替身与系统工具的 PATH。正式账号、历史工单、开发缓存、应用安装目录均不在交付源码内。
