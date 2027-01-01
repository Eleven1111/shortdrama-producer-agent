# 本地成片抽检

在仓库根目录运行下例。时间取自终版剪辑台账，参考图相对清单目录解析。先核对台账和成片属于同一版。独立调用只负责测量，不校验台账签名。

```bash
python3 - <<'PY'
import json
from pathlib import Path
from scripts.media_judge import measure
p = Path("production_manifest.json")
manifest = json.loads(p.read_text())
ledger = json.loads(Path("final_timeline_ledger.json").read_text())
print(json.dumps(measure("final.mp4", manifest, ledger["segments"], p.parent),
                 ensure_ascii=False, indent=2))
PY
```

结果为 `mode=shadow`。每个片段分四项记录，`measured` 表示取得测量值，`inconclusive` 需人工复核。程序不下载模型，不调用外部服务，不读取清单里的自评结论。报告可含对白和屏显原文，按素材权限保存。

- **动作**　OpenCV 在片段时长的 10%、30%、50%、70%、90% 处取帧。可用 `shot.post.motion_roi: [0.1, 0.4, 0.8, 0.9]` 指定归一化左、上、右、下边界，默认全帧。相邻采样灰度差超过 20 的像素占比最大值为 `peak_fraction`。镜头移动和曝光变化会影响它，瞬时动作也可能漏采。具体动作须回看。
- **人脸**　`shot.refs` 中只含一位角色时，读取 `assets.characters`、`char_` 前缀或 `kind/type=character` 指向的参考图。参考图和中帧均检出唯一正脸才计算均衡化灰度裁片的相关系数 `crop_correlation`（−1 到 1）。姿态、光照和背景会影响结果，无法据此确认身份。
- **屏显**　Tesseract 对中帧整图做英文识别，预期含中文时优先使用 `chi_sim`，缺失时在安装了 Swift 的 macOS 上调用系统 Vision。沙箱禁止访问时保留未判定。对照 `post.continuity.overlay` 的值，时间轴条目的 `continuity` 优先。忽略大小写和标点后未找到的内容列在 `unmatched`，数字和标点仍需逐帧核对。空识别也需复核。
- **对白**　FFmpeg 提取片段第一条音轨的单声道 16 kHz 混音，whisper-cli 以 CPU 自动识别语言。使用本机 `~/.cache/whisper.cpp/ggml-tiny.bin` 或环境变量 `SDP_WHISPER_MODEL` 指定的本地模型。对照 `shot.dialogue[].text` 拼接文本，`character_similarity` 为规范化字符序列的 SequenceMatcher 比率（0 到 1）。跨切点对白、重复镜头和音乐都会影响结果，分数不说明口型或说话人是否正确。

运行 `python3 -m pytest tests/test_media_judge.py -q` 检查合成片、无模型回退、参考图解析和文本比对。受控人脸框与模拟转写仅验证计算逻辑，不能用来估计真实缺陷检出率。

## 盲看与校准

```sh
python3 scripts/review_lab.py pair cut1.mp4 cut2.mp4 screening --creator writer
python3 scripts/review_lab.py reveal screening screening/public/response.json script.md
python3 benchmark/check_charts.py
python3 scripts/review_lab.py calibrate labels.json
```

首条命令随机排序并剥离容器元数据。只给独立观众或不同模型 public 子目录，保管 private.json 和剧本。观众先填 reviewer、两版 recall、prefer（A、B 或 tie）、continue_watching 布尔值及 reason，再执行 reveal 将复述和剧本并列复核。程序核验文件和自报标识，不能证明评审人身份、隐藏片内署名或判断复述是否准确。

校准文件为数组。每项包含相对路径 video、probe、布尔标签 defect。bars 直接检查图样。其他项再给出 start_s、duration_s、shot 和可选 assets。face、motion、speech 分别用 crop_correlation、peak_fraction、character_similarity 作为分数，须在看结果前指定统一 threshold，分数低于此值视为异常。ocr 比对预期 overlay。空识别为未知。

```json
[
  {"video":"bars.mp4","probe":"bars","defect":true},
  {"video":"still.mp4","probe":"motion","defect":true,"start_s":0,"duration_s":2,"threshold":0.03,"shot":{"post":{"motion_roi":[0.2,0.2,0.8,0.8]}}}
]
```

每个探针独立统计。示例阈值仅演示格式。此工具以正负各至少十条、无未知、检出率 ≥90% 且误报率 ≤10% 作为小样本筛选条件。即使满足也不会自动用于放行。正式验收要另备有使用权且未参与调参的样片，按真实缺陷分层复核。

## 固定机位动画的角色口型微调

先逐帧核对每人的嘴部与实录音频，再按角色指定需要替换的帧。此工具复用原片嘴形，适合嘴部位置和光线稳定的短镜头。转头、遮挡或镜头运动时需另行跟踪。它不会推断音素、生成新嘴形或调整声音。

```bash
python3 scripts/lip_sync.py shot.mp4 plan.json corrected.mp4
python3 scripts/audit_pack.py corrected.mp4 --out-dir qa-corrected --json
```

用原片的 SHA-256 替换下例中的占位值。帧号从零起算，首尾均包含。此例将红衣角色第 18 帧的嘴部复制到第 19 和 20 帧。所有取样均来自未修改的原片。

```json
{
  "sha256": "原片摘要",
  "edits": [
    {"role": "红衣", "box": [74, 260, 48, 30], "first": 19, "last": 20, "from": 18}
  ]
}
```

`box` 为从左上角起算的横坐标、纵坐标、宽、高，均用偶数像素。输入使用零起点、恒定帧率的 yuv420p 视频与单条音轨。依赖现有 FFmpeg 和 ffprobe。输出为无损 H.264 视频和复制的原声，不覆盖已有文件。部分播放器不支持无损 H.264，可另转普通 High Profile 播放版。输出后要回看接缝、发音前的准备动作、收口及听者反应。音轨时长相同不能证明逐字口型准确。

## 写实角色动态口型验收

在 macOS 上安装好 Swift 工具链并确保 FFmpeg、ffprobe 可用。使用系统 Vision 离线提取唇部关键点，无需 Flow、账号或模型下载。原有审片命令不带 `--realistic-lips` 时保持原行为。

### 第一次检查

为每次发言建立一个窗口，包含发言前后短暂的静音。窗口限 0.5–30 秒，按恒定帧率取整到帧，避开转场、多人抢话和音乐。以下 `chen.json` 选择画面左侧角色，region 为从左上角起算的归一化左、上、右、下边界。嘴部中心应一直留在区域内。多人同框时为每个角色分配不重叠区域。

```json
[{"role":"陈工","start_s":0,"end_s":11,"region":[0.1,0,0.55,0.8]}]
```

```sh
python3 scripts/audit_pack.py shot_05.mp4 --realistic-lips chen.json --out-dir chen --json
```

查看 `physical_probes.json` 的 `realistic_lips`。每帧记录全片帧号、嘴部中心、嘴宽、内唇垂直间距、归一化开度以及单声道 RMS。跟踪依据为区域和相邻帧的距离、尺度连续性，不做人脸身份识别。未观测到可靠目标时开度为 null。逐窗处理会临时解码 PNG，长镜头建议分句。

`voice_frames` 取窗口内 ≥ −40 dBFS 的首尾帧，`open_frames` 取发声范围前后 0.4 秒内开度 ≥ 0.1 的首尾帧。两者均从窗口第 0 帧起算，包含末帧。开度为沿嘴轴法线测得的内唇间距除以嘴宽。`active_overlap` 为语音活动帧中符合开度条件的比例。音量只能近似定位干净对白，微笑、闭唇音和换气都会影响统计。初检状态 `review` 需要看画面并听原声，不能直接判定逐音素准确。

### 复剪与漂移

保留人工核对过的原片探针。另建 `pair.json`，窗口的长度、角色和帧率需与参考一致，时间可随剪辑改变。reference 相对于窗口配置文件。参考包含多个角色时用从 0 开始的 reference_index 指定。输出目录与参考目录应分开。

```json
[
  {"role":"陈工","start_s":0,"end_s":11,"region":[0.1,0,0.55,0.8],"reference":"chen/physical_probes.json"},
  {"role":"小林","start_s":11,"end_s":16,"region":[0.5,0,0.95,0.75],"reference":"lin/physical_probes.json"}
]
```

```sh
python3 scripts/audit_pack.py dialogue.mp4 --realistic-lips pair.json --out-dir review --json
```

分别在 ±400 毫秒内匹配开度和音量曲线，计算声音位移减嘴部位移。正值表示声音滞后。相关峰至少 0.8，且比相隔两帧及以上的其他峰高至少 0.04。首末搜索边界不作判定。

- `aligned_to_reference` 表示相对原镜头的变化不超过 1 帧。原镜头自带的偏差仍应人工检查。
- `drift` 超过 1 帧，触发 CRITICAL 级 `LIP_DRIFT`，修复后再审。
- `inconclusive` 触发 `LIP_UNCERTAIN`。例如跟踪覆盖率不足 90%、语音或嘴部变化不足、无法唯一匹配、缺少 Vision。需重新划定窗口或人工复核，不算通过。

阈值是当前项目的初始筛查设置。每个窗口均须在审片模板的 `lips_0`、`lips_1` 等字段填写窗口内 MM:SS 和独立观察。正式送审仍应带上清单和时间轴。该功能不自动修改嘴形、配音或成片。
