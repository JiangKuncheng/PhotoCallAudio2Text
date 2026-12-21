# 通话转写助手

把通话录音（微信通话、电话录音等）在本地转成文字，并自动区分「通话者1 / 通话者2」。

音频和文字全程留在你自己的电脑上，不依赖任何云端 API。

## 一、调研结论：有没有现成的开源项目

先说结论：**有非常成熟的开源模型和组件，但没有一个“开箱即用、专为通话录音分双方”的成品 App**。所以本项目把最合适的开源模型组合起来，封装成可直接使用的产品。

调研到的主要开源项目（2026-12）：

- [modelscope/FunASR](https://github.com/modelscope/FunASR)（21k+ star）：阿里达摩院语音工具包，中文识别 Paraformer、VAD、标点恢复、说话人分离 Cam++ 一站式。**本项目采用它作为核心引擎。**
- [openai/whisper](https://github.com/openai/whisper) 与 [faster-whisper](https://github.com/SYSTRAN/faster-whisper)：多语言通用识别，本项目安装了 faster-whisper 作为兜底。
- [pyannote/pyannote-audio](https://github.com/pyannote/pyannote-audio)（10.9k star）：学术界最强说话人分离组件之一（部分模型需要申请授权，故本项目未默认依赖）。
- [m-bain/whisperX](https://github.com/m-bain/whisperX)：Whisper + 时间对齐 + 说话人分离。
- [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（16.7k star）：基于 onnxruntime 的离线识别/说话人分离，支持 Android/iOS/HarmonyOS，是“以后做成真正的手机离线安装包”的最佳底座。
- [niedev/RTranslator](https://github.com/niedev/RTranslator)、[Saik0s/Whisperboard](https://github.com/Saik0s/Whisperboard)、[RisorseArtificiali/anti-vocale](https://github.com/RisorseArtificiali/anti-vocale)：移动端离线识别/翻译的参考实现。

## 二、产品设计（详见 docs/PRD.md）

核心思路：

- 通话录音如果是双声道（双方分别录在左右声道），直接按声道区分通话者，准确率最高。
- 如果是单声道混合音频，则用 AI 说话人分离（Cam++）。
- 电脑做识别，手机用浏览器访问，体验接近原生 App（可“添加到主屏幕”）。

## 三、项目结构

```
backend/            FastAPI 服务与转写引擎
  app.py            接口服务（上传音频 → 异步转写 → 查询结果）
  engine.py         识别 + 双声道分人 / 单声道说话人分离
  audio_utils.py    任意音频格式解码为 16kHz
frontend/           手机端 PWA（界面）
scripts/
  transcribe_cli.py 命令行转写工具
docs/
  PRD.md            产品需求文档
models/             下载的本地模型（自动生成，约 2.1GB）
output/             转写结果输出（自动生成）
```

## 四、快速开始

### 1. 安装依赖（已完成的话可跳过）

需要 Python 3.12。在项目根目录：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

> 说明：`torch` 固定为 2.4.1，因为更老的 FunASR 模型代码依赖 `torch.jit.script`，太新的 torch（2.16）已移除该接口。

### 2. 启动服务

```powershell
$env:MODELSCOPE_CACHE = "D:\data\codes\PhotoCallAudio2Text\models"
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

首次启动会自动下载模型（约 2.1GB，模型缓存在 `models/` 目录）。首次加载模型需要约 1 分钟。

### 3. 使用

- 电脑浏览器打开：`http://localhost:8000`
- 手机（与电脑同一局域网）打开：`http://<电脑IP>:8000`，例如 `http://192.168.1.8:8000`
- 在手机浏览器菜单里选“添加到主屏幕”，即可像 App 一样使用。

选择通话录音文件后等待转写完成，即可看到带时间戳和「通话者1/通话者2」标签的对话稿，支持复制、导出 TXT 和 SRT 字幕。

转写过程是**流式分句输出**：不是等整段识别完才显示，而是每识别完一句，前端立刻显示一句（带说话人和时间戳）。

### 4. 纯命令行转写

```powershell
$env:MODELSCOPE_CACHE = "D:\data\codes\PhotoCallAudio2Text\models"
.\.venv\Scripts\python.exe scripts\transcribe_cli.py 你的录音.aac --out output
```

## 五、当前效果

用你放在目录里的 `WeChatRecording_20261218102926.aac`（7 分多钟微信通话录音）实测：

- 音频为双声道，系统自动判定为“双声道分人”，左右声道分别识别后再按时间合并。
- 逐句流式输出，识别完一句立刻显示一句；实测识别速度约 0.28 倍实时（7 分钟音频约 2 分钟出结果，不含首次加载模型的约 1 分钟）。
- 输出文件：`output/WeChatRecording_20261218102926.json`（结构化结果）、`output/WeChatRecording_20261218102926.txt`（对话稿）。

## 六、后续可以做的事

- 用 sherpa-onnx 或 whisper.cpp 把模型压到手机端，做成真正的离线 Android/iOS 安装包。
- 说话人重命名（把“通话者1”改成具体人名）。
- 转写后自动摘要、提取待办事项。
- 对单声道通话进一步优化说话人分离的准确率。

## 七、常见问题

- 提示“不支持的音频格式”：确认后缀在 AAC/AMR/M4A/MP3/WAV/OPUS/OGG/FLAC/MP4/M4B/WMA/3GP/CAF/WEBM 中。
- 首次转写慢：模型加载 + CPU 推理，属于正常现象；同一服务进程内第二次转写会快很多。
- 手机打不开：确认手机和电脑在同一网络，且防火墙放行了 8000 端口。

