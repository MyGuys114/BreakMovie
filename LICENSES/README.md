# 第三方组件与许可证清单

本项目自身：**MIT**，见仓库根 `LICENSE`。

发布 `v0.1.0-alpha` 时，二进制包与源码包**都要**带上本目录的内容。

> 预览播放出声使用 **Qt Multimedia**（LGPLv3，与其他 Qt 模块相同）。
> Qt 的 multimedia 插件自带一份 **FFmpeg 7.1.3（LGPL 2.1+）**，随包分发；
> 它与 `ffmpeg_bridge/bin/` 下的 FFmpeg 是两份不同的构建，许可文本都用 `FFmpeg-LICENSE.md` 与 `LGPL-2.1.txt`。

## 1. 逐项清单

| 组件 | 用在哪 | 许可证 | 分发义务 | 现状 |
| --- | --- | --- | --- | --- |
| PySide6 6.11.1 / Qt 6.11.1 | 界面（QtCore / QtGui / QtWidgets / QtOpenGLWidgets）**与预览出声（QtMultimedia）** | 多重许可：`LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`（见 `PySide6-LicenseRef-Qt-Commercial.txt`） | **本项目选 LGPL-3.0 分支**、动态链接；须附 LGPLv3 文本与版权声明、提供对应源码获取途径、允许用户替换 Qt 库、不阻碍用户运行修改版 | **已齐**：`LGPL-3.0.txt`、`GPL-3.0.txt`（LGPLv3 引用它）、`PySide6-LicenseRef-Qt-Commercial.txt` |
| FFmpeg 共享库（`ffmpeg_bridge/bin/*.dll`：avcodec-63 / avformat-63 / avutil-61 / swscale-10 / swresample-7） | 解码与编码（`ffmpeg_bridge/`） | LGPL（共享库形态；本机这份构建不带 GPL 模块） | 随包附带 LGPL 文本与来源说明；共享库形态已满足「可替换」 | **已齐**：`FFmpeg-LICENSE.md`、`LGPL-2.1.txt`；来源：BtbN / gyan.dev 的 LGPL 共享构建（Release notes 已写） |
| libopenh264 | 编码（`bmk_ffmpeg.dll` 默认调用 `libopenh264`，缺失时回退 FFmpeg 自带的 `mpeg4`） | **BSD-2-Clause**（与 MIT 兼容） | 保留版权与许可声明 | **已齐**：`BSD-2-Clause-openh264.txt`（Cisco 二进制许可原文） |
| MinGW-w64 GCC 运行时（`libgcc` / `libstdc++`，`bmk_ffmpeg.dll` 静态链接） | 编解码 DLL 的运行时 | GPL-3.0 **带 GCC Runtime Library Exception** | 例外条款允许闭源与异许可程序链接 | **已齐**：`GCC-Runtime-Library-Exception.txt` + `GPL-3.0.txt` |
| Python 3.11.5（`python311.dll`、`python3.dll` 与标准库） | 程序运行时 | **PSF-2.0**（Python Software Foundation License） | 随包附带许可全文与版权声明 | **已齐**：`Python-3.11.txt`（取自本机 Python 安装目录的 `LICENSE.txt`） |
| OpenSSL 3.0.9（`libcrypto-3.dll`） | `hashlib` / `ssl` 的底层实现（Python 运行时依赖） | **Apache-2.0** | 附带许可全文，保留版权与声明 | **已齐**：`OpenSSL-3.0.txt`（取自 OpenSSL 3.0.9 仓库的 `LICENSE.txt`） |
| libffi（`libffi-8.dll`） | `ctypes` 的底层实现 | **MIT** | 附版权与许可声明 | **已齐**：`libffi-MIT.txt` |
| Microsoft Visual C++ 运行库（`msvcp140*.dll`、`vcruntime140*.dll`） | Qt / PySide6 与 Python 的运行时依赖 | 微软「可再分发代码」条款（Microsoft Visual C++ Redistributable 许可） | 只随程序分发，不得单独出售或反编译 | 无独立许可文本：微软条款内置于 Visual Studio 安装包，许可页为 <https://visualstudio.microsoft.com/license-terms/>，本目录不收录全文 |
| Nuitka 4.2 | 只用于打包（不进产物） | Apache-2.0（与 MIT 兼容） | 无（构建工具） | 记在 `requirements-dev.txt` |

**本项目没有使用**：GPL-only 的 Qt 附加模块（QtCharts / QtDataVisualization / QtVirtualKeyboard 等）、
libx264（GPL）、任何需要登录或联网激活的依赖。

## 2. 许可全文的来源

| 文件 | 来源 |
| --- | --- |
| `LGPL-3.0.txt` | <https://www.gnu.org/licenses/lgpl-3.0.txt> |
| `GPL-3.0.txt`（LGPLv3 会引用它） | <https://www.gnu.org/licenses/gpl-3.0.txt> |
| `LGPL-2.1.txt`（FFmpeg 的绝大多数文件用它） | <https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt> |
| `FFmpeg-LICENSE.md` | <https://raw.githubusercontent.com/FFmpeg/FFmpeg/master/LICENSE.md> |
| `BSD-2-Clause-openh264.txt` | <https://www.openh264.org/BINARY_LICENSE.txt> |
| `PySide6-LicenseRef-Qt-Commercial.txt` | PySide6 6.11.1 自带（`pyside6-6.11.1.dist-info/licenses/`） |
| `GCC-Runtime-Library-Exception.txt` | GCC 运行时例外条款（MinGW-w64 随附） |
| `Python-3.11.txt` | 本机 Python 3.11.5 安装目录的 `LICENSE.txt`（官方说明见 <https://docs.python.org/3/license.html>） |
| `OpenSSL-3.0.txt` | <https://raw.githubusercontent.com/openssl/openssl/openssl-3.0.9/LICENSE.txt> |
| `libffi-MIT.txt` | <https://raw.githubusercontent.com/libffi/libffi/master/LICENSE> |

这些文件**随二进制包与源码包一起分发**（`make_release.py` 会把整个 `LICENSES/` 打进二进制包）。

## 3. LGPLv3 四项义务的落地情况

1. **附许可证文本 + 归属**：`LICENSES/` 全套随包（LGPLv3、GPLv3、LGPLv2.1、FFmpeg、openh264、
   Python、OpenSSL、libffi、Qt 声明）。
2. **提供 LGPL 部分源码获取途径**：Release notes 里写明 PySide6 6.11.1 / Qt 6.11.1 的官方源码地址
   （<https://download.qt.io/official_releases/QtForPython/> 与 <https://download.qt.io/official_releases/qt/>）。
   本项目**没有修改** Qt / PySide6 / FFmpeg 的任何源码。
3. **允许用户替换该库**：**分发形态仍以 `--standalone` 的目录版为准**（`build_release.bat` →
   `dist\BakerMovie-v0.1.0-alpha-win64.zip`）：Qt / FFmpeg 库就摆在 `BakerMovie.exe` 旁边，用户直接替换
   `PySide6\` 下的库即可。
   > **单文件版**（`build_release_onefile.bat`，用 `--onefile` 把内容压进一个 exe，产物摆在 `完成\`）
   > 每次启动会把内容解到 `%TEMP%\onefile_*` 再运行，替换库不方便，**因此它不替代目录版**：
   > 对外分发 LGPL 组件时使用目录版（或同时提供目录版），单文件版只适用于「拿到一个文件即可运行」的场合。
4. **不阻碍用户运行修改版**：没有签名校验、没有加密狗、没有联网校验。

## 4. Qt 模块清单核对

打包后必须在产物里核对：真实导入的 Qt 模块只有
`QtCore` / `QtGui` / `QtWidgets` / `QtOpenGLWidgets`（再加 PySide6 运行时依赖的 `QtSvg` / `QtNetwork` 等基础库），
**不得出现** `QtCharts` / `QtDataVisualization` / `QtVirtualKeyboard` 这类 GPL-only 附加模块。
核对方法：看产物目录里 `PySide6\Qt6*.dll` 的文件名，把结果记进 Release notes。
