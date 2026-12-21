# 安卓 APK 构建说明（源码 → APK）

本仓库只提交源码，不含大体积的模型、SDK 和预编译库。按下面步骤即可从源码构建出 `通话转写助手.apk`。

## 1. 准备构建环境

需要：

- JDK 17（例如微软 OpenJDK 17 或 Temurin 17）
- Android SDK（platform-tools、platforms;android-34、build-tools;34.0.0）
- Gradle 8.9

设置环境变量：

```powershell
$env:JAVA_HOME = "C:\path\to\jdk17"
$env:ANDROID_HOME = "C:\path\to\android-sdk"
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
```

并在 `apk_build/local.properties` 里写入：

```properties
sdk.dir=C\:\\path\\to\\android-sdk
```

## 2. 下载依赖库（sherpa-onnx AAR）

下载 sherpa-onnx v2.0.4 的安卓 AAR，放到 `apk_build/app/libs/`：

```
https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.4/sherpa-onnx-2.0.4.aar
```

## 3. 下载模型

放到 `apk_build/app/src/main/assets/model/`：

| 用途 | 文件 | 来源 |
| --- | --- | --- |
| 中文语音识别 | `model.int8.onnx`、`tokens.txt` | HuggingFace 仓库 `csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09` |
| 中文标点 | `punc.onnx`（由 `model.int8.onnx` 改名） | HuggingFace 仓库 `ranger810/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12-int8` |

## 4. 构建

```powershell
gradle.bat -p apk_build assembleRelease
```

产物在 `apk_build/app/build/outputs/apk/release/app-release.apk`，即约 186MB、arm64、已签名（debug key）的离线安装包。

## 备注

- 依赖里已包含 `org.jetbrains.kotlin:kotlin-stdlib:1.9.24`，这是 sherpa-onnx Java 接口运行所必需的，缺少会导致 `NoClassDefFoundError: kotlin.jvm.internal.Intrinsics`。
- 正式发布建议换成自己的签名（当前用 debug key 签名，仅便于侧载安装）。

