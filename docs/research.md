# 开源项目与模型调研记录

调研时间：2026-12-18。调研渠道：GitHub API 搜索、Bing 搜索（网络环境限制下部分站点不可直连，GitHub 与 HuggingFace 镜像可用）。

## 1. 需求对应的技术拆解

| 需求 | 对应技术 | 可选方案 |
| --- | --- | --- |
| 语音转文字（中文为主） | ASR | FunASR Paraformer、Whisper、sherpa-onnx |
| 区分通话双方 | 说话人分离 / 双声道分离 | Cam++、pyannote、声道直接区分 |
| 去掉静音、切句 | VAD | FSMN-VAD、Silero VAD、WebRTC VAD |
| 加标点 | 标点恢复 | CT-Transformer |
| 本地手机 App | 前端 | PWA / sherpa-onnx Android / whisper.cpp |

## 2. 候选开源项目

### FunASR（采用）

- 仓库：modelscope/FunASR，约 21k star。
- 优势：中文识别 Paraformer 精度高、CPU 速度快；自带 VAD、标点、Cam++ 说话人分离，一条流水线覆盖全部需求；ModelScope 国内可达，模型下载稳定。
- 劣势：模型体积大（本项目组合约 2.1GB）；更老的模型代码对 torch 版本敏感。

### sherpa-onnx（未来做成真·手机离线包时采用）

- 仓库：k2-fsa/sherpa-onnx，约 16.7k star。
- 优势：onnxruntime 推理，支持 Android/iOS/HarmonyOS 与嵌入式；包含 STT、VAD、说话人分离。
- 劣势：中文预训练模型精度与易用性弱于 FunASR，需要较多工程整合。

### pyannote-audio / WhisperX（参考）

- pyannote-audio 约 10.9k star，说话人分离的学术基准组件。
- WhisperX = Whisper + 强制对齐 + pyannote 说话人分离。
- 两者部分模型需要 HuggingFace 授权，不适合“零配置本地部署”，故仅作参考，不作为默认依赖。

### 移动端参考实现

- RTranslator（Android，本地实时翻译，whisper on-device）
- Whisperboard（iOS，whisper.cpp on-device 转写）
- anti-vocale（Android，本地语音消息转写）

## 3. 结论

“识别模型”和“说话人分离组件”都有成熟开源实现，直接推荐 FunASR 作为本项目引擎；真正的手机离线安装包后续可基于 sherpa-onnx 实现。二者之间，本项目先用「电脑推理 + 手机 PWA」方案交付，因为它在当前环境下最快、最稳定，且完全本地。

