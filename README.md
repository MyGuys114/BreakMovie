# BakerMovie

**创作无制限** —— 面向 MAD / AMV 创作者的视频编辑与特效合成软件，开源免费（MIT）。

> 当前版本：**v0.1.0-alpha**（预览版 / Preview，公开发布）。
> 本版为 alpha，功能尚未完整，请先阅读下面的「已知限制」。

## 这是什么

BakerMovie 的目标：让创作者**在任何配置的电脑上**都能流畅完成 MAD / AMV 创作，包括
打谱对帧、卡点、片段剪切、特效合成与渲染导出。

技术路线（已确定）：

- 当前原型：Python 3 + PySide6（Qt 6）
- 未来：逐步迁移到 C++ + Qt 6
- 渲染后端：Vulkan → DirectX 11 → OpenGL 三级降级
- 工程文件：后缀 `.bkmpj`，内容是**人类可读的 TOML**，可手改、可 Git diff
- 多语言：`Language/*.lang`（INI 风格），新增一个文件即可增加一种语言

## 已知限制（alpha 版本）

- **只有 OpenGL 路径**：预览走 Qt / OpenGL。**Vulkan 与 DirectX 11 的自动检测与降级尚未实现**，
  本版不得被理解为已有 Vulkan 支持。
- **音频**：导出时把最上面那条「未隐藏、未静音」轨道的音频混成 AAC 写进 MP4
  （静音与隐藏轨道不出声）；**预览只在前向 1 倍速播放时出声**，没有独立音频轨，
  也没有音量与淡入淡出的界面输入框。
- **Windows 7 支持尚未确定**：Qt 6 官方只支持 Windows 10（1809+）/ Windows 11，
  这与项目「平台从 Win7 到 Win11」的目标冲突，当前状态为**未决定**：既不声称支持，也不声称放弃。
- **工程导出范围**：导出的是**工程内容的范围**（最早片段起点 → 最晚片段终点），不是整条画布；
  时间线为空时不执行导出，并提示原因。
- **没有素材的时段是黑屏**：放完最后一段素材之后、以及两段素材之间的空隙，**预览与导出都是黑帧**
  （预览不再把上一帧留在画面里）；导出只到内容末尾，不会跟着画布多导一段黑帧。
- **预览有声，但只限「正放 1 倍速」**：时间线播放时把混音送到声卡（`Window/audio_playback.py`）；
  **倒放与 J/K/L 倍速播放静音**（音频无法跟随）；双击素材的单素材预览仍无声；
  没有声卡的机器自动降级为无声，不报错。
- **撤销 / 重做只有一版**：片段移动、改时长、拆分、增删与标记点都进历史（上限 100 步），
  但**轨道增删与轨道属性（静音 / 隐藏 / 锁定）的改动不进历史**，撤销不会恢复它们。
- 时间线片段的媒体源字段（素材路径 / 入点）已加进数据结构（`timeline_model.py`），
  导入时间线时写入。

## 运行

环境：**Python 3.11.5**、**PySide6 6.11.1**（见 `requirements.txt`）。

```powershell
pip install -r requirements.txt
python ui_mainwindow1.py
```

启动后：`File > Import` 选择一个视频 → 双击素材打开预览 → 播放 / 逐帧。

### 时间线操作（参考 Vegas / After Effects / AviUtl2）

| 操作 | 说明 |
| --- | --- |
| 导入素材 | `File > Import` 只把素材放进**素材库**（带缩略图）；上时间线需要**从素材库拖到时间线**（落点决定轨道与起点，多个素材依次向后排列）。资源管理器中的视频文件也可以直接拖进时间线 |
| 播放 / 暂停 | `▶` 按钮、`Space`、`Enter` 均可：按 fps 推进**时间线播放头**并逐帧合成预览；到片尾自动停止；设了工作区就在工作区内循环 |
| J / K / L 穿梭 | `J` 倒放、`K` 停止、`L` 正放；**同方向连按加速**（1→2→4→8 倍，定时器间隔随之改变），倒放同样在工作区内循环 |
| 切一刀（VEGAS 键） | `S` 在播放头处切一刀（与 `Ctrl+K` 等价） |
| 循环区（工作区）两端 | `I` 把起点设为播放头、`O` 把终点设为播放头（也可以拖标尺顶端那条蓝条） |
| 上一帧 / 下一帧 | `←` / `→` 按钮按帧移动播放头（并刷新预览），与键盘 `←` `→` 等价 |
| 裁剪 | 拖左边缘裁入点（**画面内容不动**、尾部不动，入点同步平移）；拖右边缘裁出点；两者都不能超过素材本身的长度与开头 |
| 标尺 | 上行时间码、下行帧号；**放大到看得见一帧**（约 6 px/帧以上）时绘制帧格线，帧号按不重叠的步长标出 |
| 按帧吸附 | 吸附候选始终包含最近的帧边界；片段起点、终点与最小片长都按**帧**计算（1 帧） |
| 拖片段 | 按住拖动即移动（吸附到帧 / 播放头 / 工作区两端 / 同轨其它片段边缘）；拖左 / 右边缘改入出点 |
| 多选 | `Ctrl+点击` 增减选择；`Shift+在空白处拖动` 框选；拖动时选中的片段一起移动 |
| 切一刀（`Ctrl+K`） | 把播放头放到位置，按 `Ctrl+K`：选中的片段在播放头处断开（两段入点连续） |
| 复制粘贴 | `Ctrl+C` / `Ctrl+V`（粘贴到播放头处，保持相对位置与原轨道）、`Delete` 删除 |
| 标记点（卡点） | `M` 在播放头处添加标记点、`Shift+M` 删除最近的一个、`F2` 为最近的标记点**改名**（右键标记点亦可）；名字写在标尺上，随工程存进 `[[marker]]` 的 `label`；**片段边缘在 ±5 帧内吸附到它** |
| 撤销 / 重做 | `Ctrl+Z` 撤销、`Ctrl+Y`（或 `Ctrl+Shift+Z`）重做；移动、改时长、拆分、增删片段与标记点都进历史，最多 100 步 |
| 设置 | `File > 设置`（界面对话框骨架取自 `Window/ui/setting.ui`）：左侧分类、右侧分页，确定后**立即生效**并写进 `Settings/settings.toml`，重启保持 |
| 最近打开的工程 | `File > 最近打开的`：最多 10 条，最近打开的排最前；一条都没有时显示 `（空）`（灰色、不可点击）；达到上限后移除最早的一条。列表存在 `Settings/settings.toml` 的 `[recent] projects` 里，重启后保留 |
| 工作区 | 标尺顶端那条蓝条即循环预览范围；拖两端改范围、拖条身整段平移（循环区由它决定） |
| 时间显示 | `T` 键在「时间码」与「帧号」之间切换（`00:00:01 / 00:01:00` ↔ `30帧 / 1800帧`） |
| 播放头 | 点击 / 拖动轨道区空白处；`←` / `→` 逐帧（`Shift` 十帧）、`Home` / `End` 首尾 |
| 缩放 | `Ctrl+滚轮`、`+` / `-`（2～4000 像素/秒） |
| 轨道头 | 双击轨道名就地改名；右侧三个按钮为**静音 `M` / 隐藏 `H` / 锁定 `L`**；拖行底边改行高（20～90 px） |
| 锁定 | 锁定的轨道不参与命中：片段无法选中、无法拖动、无法切分，模型层也拒绝增删改 |
| 双击空白轨道 | 在该位置添加一个 3 秒占位片段 |

### 右键菜单（按点击位置给出不同菜单项）

每个菜单项都直接调用既有的动作函数（快捷键与菜单共用同一套逻辑，两处行为一致）。当前不可用的
菜单项**显示为灰色**而不隐藏，便于看出该位置本来提供哪些操作。

| 右键点在 | 菜单项 |
| --- | --- |
| 时间线片段上 | 剪切 `Ctrl+X` · 复制 `Ctrl+C` · 粘贴 `Ctrl+V` ／ 在播放头处拆分 `Ctrl+K` · 删除 `Delete` ／ 取消选择 · 撤销 · 重做 |
| 轨道头 | 重命名轨道 ／ 静音·取消静音 · 隐藏·显示 · 锁定·解锁（文字随当前状态变化） |
| 标记点上 | 删除这个标记点 |
| 标尺 / 空白 | 在播放头处加标记点 · 删除最近的标记点 ／ 工作区起点、终点设为播放头 · 清除工作区 ／ 在此处加占位片段（落在轨道行上才可用）· 粘贴 |
| 素材列表条目 | 加到时间线 · 预览 · 在文件夹中显示 ／ 从列表移除选中项 · 从列表移除 |

静音 / 隐藏 / 锁定的菜单项作用于**右键所在的那一条轨道**：右键会先把该轨道选为当前轨道，
与 Vegas 的行为一致。`Ctrl+X` 同样提供：剪切内容进剪贴板并删除原片段，整体只算**一步撤销**。

### 界面语言

界面文案全部来自 `Language/*.lang`（INI 风格，唯一文案来源）。内置五种语言：
`en`（英文，基准语言）、`zh_CN`（简体中文）、`zh_TW`（繁體中文）、`ja`（日本語）、`ko`（한국어）。

第一次启动按**系统语言与地区**自动选择一份：中文（中国）用简体、中文（台湾 / 香港）用繁體、
日语系统用日语、韩语系统用韩语，其余落到英文（并提示一次）。选择顺序为：

1. `Settings/settings.toml` 里的 `[ui] language`（在设置里选过语言即写入）
2. 按系统语言匹配 `Language/` 下已有的 `.lang`
3. 基准语言 `en.lang`

换语言有两种方式：

- 界面里 `File > 设置` → 左侧选「界面」→ 语言下拉选择，**立即生效**并写进
  `Settings/settings.toml`，重启保持（菜单、轨道默认名、属性面板那行、状态栏文案会一次全部切换；
  手动改过的轨道名不会被翻译覆盖）；
- 或者直接编辑 `Settings/settings.toml`：

```toml
[ui]
language = "zh_CN"
```

然后重启程序。缺键按「当前语言 → `fallback` → `en.lang` → 英文源文」回退，
不会显示键名。加语言只需把 `xx.lang` 放进 `Language/`，不用改代码。

### 设置对话框内容（`File > 设置`）

对话框界面骨架来自 `Window/ui/setting.ui`（左侧分类列表 + 右下角确定 / 取消），
右侧内容区按分类分页。三类设置都落在 `Settings/settings.toml`：

| 分类 | 设置项 | 写进 TOML | 生效方式 |
| --- | --- | --- | --- |
| 界面 | 界面语言（`en` / `zh_CN` / `zh_TW` / `ja` / `ko`） | `[ui] language` | 确定后立刻换语言（重新装翻译器 + 重画界面） |
| 时间线 | 时间线位置显示：时间码 / 帧号 | `[timeline] position` | 立刻生效；等价于按 `T` 键（按 `T` 也会写回设置） |
| 时间线 | 吸附到播放头、片段边缘、标记点与刻度 | `[timeline] snap` | 立刻生效；关掉后仍按帧对齐，只是不再吸附到其它位置 |
| 导出 | 视频编码器：自动 / H.264(OpenH264) / MPEG-4 | `[export] video_codec` | 下次导出生效（自动即先用 openh264，缺失时回退 mpeg4） |
| 导出 | 导出时写入音频（AAC 128k） | `[export] write_audio` | 下次导出生效；关掉后不写入音频 |

### 界面窗口（`Window/ui/` 全部接入）

`Window/ui/` 里的每个 `.ui` 现在都对应一个实际窗口（`pyside6-uic` 生成 `*_ui.py`，
在 `ui_mainwindow1.py` 里按名字引用；`mainwindow.ui` 对应主窗口本体）：

| `.ui` | 窗口 | 从哪进 | 干什么 |
| --- | --- | --- | --- |
| `mainwindow.ui` | 主窗口 | 启动 | 四个停靠面板 + 时间线（界面形态固定） |
| `setting.ui` | 设置 | `File > 设置` | 界面语言 / 时间线显示与吸附 / 导出编码器与音频开关 |
| `render.ui` | 导出设置 | `File > Export` | 输出路径、宽 / 高 / 帧率（数字框）、质量滑杆与数字框联动、编码器（自动 / H.264 / MPEG-4）、音频开关、预估帧数 |
| `process.ui` | *（已停用）* | — | 导出进度改用标准 `QProgressDialog`；`.ui` 源文件保留，`process_ui.py` 与 `ProcessDialog` 已删除 |
| `error.ui` | 错误详情 | 导入 / 打开 / 保存 / 导出出错时 | 大字标题 + 只读详情（全文，不被状态栏截断）+「确定」/「复制详情」 |
| `plugin.ui` | 插件 | `Utility > Plugin` | 列出**程序旁边**的 `Plugin/` 目录（打包版就是 exe 旁边）；**本版不加载插件**（接口排在 v0.7.0），窗口里写明了 |
| `script.ui` | 脚本 | `Utility > Script` | 列出**程序旁边**的 `Script/` 目录；**本版不执行脚本**（脚本接口排在 v0.8.0），窗口里写明了 |
| `about.ui` | 关于 | `Help > About` | 版本与署名 |

### 导出

`File > Export` → 先弹出**导出设置**窗口（`render.ui`：输出路径 / 质量 / 宽 / 高 / fps /
格式），确定后开始导出，进度显示在标准 `QProgressDialog` 中（可取消）。
**导出范围 = 工程内容的开头到结尾**
（所有轨道上片段的最早起点 → 最晚终点），**不是时间线的画布长度** ——
画布默认 2 分钟（30fps 即 3600 帧），按画布导出会在内容之后拖一段黑帧；时间线上没有
片段时提示「没有可导出的内容」，不会直接导出一段黑帧。

导出分两段：先把时间线逐帧渲染成临时导帧文件
（`<输出>.frames`，进度写 `<输出>.frames.toml`，**人类可读**），再交给编码库写成 MP4
（默认 `libopenh264`，缺失时回退 FFmpeg 自带的 `mpeg4`；两者都不是 GPL 许可）；
同时把音频混成 **AAC 48kHz 立体声** 128kbps 写进同一个文件
（音频规则与画面一致：最上层未隐藏、**未静音**的轨道出声，其余时段补静音）。
- **质量（0–100）**：码率旋钮。50 = 原来的默认码率（`w*h*fps/20`），0 → 0.25 倍，
  100 → 1.75 倍（低于 200 kbps 会被抬到 200 kbps）。**实测**：640×360@30 的 15 帧测试片，
  H.264(OpenH264) 下 50→159 KB、100→176 KB；**MPEG-4 在这样的短片上没有可见差别**，
  素材更长才会按目标码率调节。
- **宽 / 高 / fps**：不给就用「第一个有素材的片段」的原始分辨率与工程的 fps；
  其它分辨率的片段用 swscale 缩放。
- **断点续传**：进度文件里带工程指纹（工程 TOML + 宽高 + fps 的 sha256）。
  程序被强制结束后重新导出会**从已完成帧继续**；工程改过、指纹对不上就从头导出，不产生错帧。
- **取消**：导帧阶段停止会保留进度；编码阶段停止会删除半成品 mp4，但保留导帧（下次只重新编码）。

### 解码 / 编码桥接层（ffmpeg_bridge）

它不是 pip 包，需要已有的二进制：

- `ffmpeg_bridge/bmk_ffmpeg.dll`（自建 DLL：解码 `bmk_open/next_frame/…` + 编码 `bmk_export_*`）
- `ffmpeg_bridge/bin/*.dll`（FFmpeg 共享库，LGPL）

这两处二进制**不入 Git**（见 `.gitignore`），发布包会随附。
重新构建：`ffmpeg_bridge\build_dll.bat`（需要 MinGW-w64 g++ 与 `third_party/ffmpeg`）。

### 工程文件（`.bkmpj`）

工程后缀是 `.bkmpj`，**里面的内容仍然是 TOML 文本**（`[project]` / `[[track]]` / `[[track.clip]]` /
`[[marker]]`），照样能手改、能 Git diff。`File > Save As` 里不写后缀会自动补上 `.bkmpj`；
新建工作区时那份空白工程叫 `project.bkmpj`；旧的 `.toml` 工程文件内容相同，改扩展名即可打开。

### 日志与 `-debug`

各功能都带日志（`logging`），**同时输出到控制台**（stdout），格式是
`时间 级别 模块: 消息`，例如：

```
14:31:07 INFO    Window.app: Project opened: D:\work\demo.bkmpj (3 clips)
```

源码版直接有控制台：`python ui_mainwindow1.py`，`python ui_mainwindow1.py -debug` 输出 DEBUG 级细节。

**编译版默认不带控制台**（`build_release.bat` 里是 `--windows-console-mode=disable`），
查看日志需要加参数：

```powershell
BakerMovie.exe -debug      # 现开一个控制台窗口，日志级别降到 DEBUG
```

不加 `-debug` 时日志照样在运行，只是没有窗口显示；`-debug` 这个参数不会传给 Qt。

## 打包成发布版

```powershell
python -m pip install -r requirements-dev.txt   # Nuitka 4.2
build_release.bat                               # 目录版：build\ui_mainwindow1.dist\BakerMovie.exe
build_release_onefile.bat                       # 单文件版：build\BakerMovie-onefile.exe（带 bkm.ico 图标）
python make_release.py                           # 把目录版打成 dist\ 的两个 zip + SHA256SUMS
python make_sha256.py --check dist\SHA256SUMS    # 按清单核对
```

产物目录里会带 `Language\*.lang`、`ffmpeg_bridge\*.dll`、`LICENSE`（缺少任何一项都无法运行）。

两种形态的差别：

| | 目录版（`build_release.bat`） | 单文件版（`build_release_onefile.bat`） |
| --- | --- | --- |
| 产物 | `BakerMovie.exe` + 一堆 DLL / 插件 | **一个** `BakerMovie.exe` |
| 启动 | 直接运行 | 每次先把内容解到临时目录再运行（慢一两秒） |
| Qt / FFmpeg 库 | 位于 exe 旁边，用户可替换 | 在 exe 里，不便替换（LGPL 的「可替换库」由目录版满足） |
| 设置 | `Settings\settings.toml` | 同样在**exe 旁边**的 `Settings\`（首次运行自动创建，可随目录迁移） |
| 语言 | `Language\*.lang` | `Language\*.lang`（放在 exe 旁边就优先使用它，新增一个文件即增加一种语言） |

### `完成\` 目录（可以直接打包发给别人）

```powershell
BakerMovie.exe            单文件主程序（图标 bkm.ico）
README.md
LICENSE
DOCS\                     docs/ 里的说明与发布说明
LANGUAGE\                 *.lang 翻译（放 exe 旁边会被优先读取）
LICENSES\                 第三方许可全文
Plugin\                   插件目录（放 exe 旁边，`Utility > Plugin` 列的就是它）
Script\                   脚本目录（放 exe 旁边，`Utility > Script` 列的就是它）
```

`SETTINGS\` 在第一次运行后自动创建（里面是 `settings.toml`：语言、最近打开的工程等）；
`third_party\` 不随包发布（只有编译用的头文件与导入库）。
发布说明见 `docs/release_notes_v0.1.0-alpha.md`，第三方许可见 `LICENSES/README.md`。

## 自检（改完代码先跑这个）

```powershell
python tests/smoke_test.py        # 界面：窗口起得来、面板/时间线在位、设置/右键/五个窗口、工程存开
python tests/timeline_test.py     # 时间线：帧格/行高/锁定/多选/切一刀/复制粘贴/工作区/标记点/VEGAS 键位
python tests/render_test.py       # 渲染器：隐藏轨道/素材内位置/按帧解码/解码器缓存
python tests/export_test.py       # 导出：两段式/断点续传/取消/工程指纹/编码器与音频开关/真素材往返
python tests/language_test.py     # 语言模块：回退链、容错、占位符、键名覆盖
python tests/model_test.py        # 数据层：片段媒体源、拆分、工程 TOML 读写、标记点名字
python tests/path_test.py         # 路径卫生：源码里不许写死绝对路径
python Language/compare.py        # 对比 en.lang 与其它语言：缺键 / 占位符不一致
```

预期：七个 `tests/*.py` 逐条 `[ok]` 并分别以「冒烟通过 / 时间线通过 / 渲染器通过 / 导出通过 /
语言模块通过 / 数据层通过 / 路径检查通过」结束，`compare.py` 输出 `[ok] zh_CN：与 en 一致`，
退出码都是 0。`smoke_test.py`、`render_test.py` 与 `export_test.py` 中依赖真素材的条目会用
环境变量 `BAKERMOVIE_SAMPLE_MEDIA` 定位示例视频，找不到就跳过该条。

## 代码结构

以前是一个 3400 行的单体 `ui_mainwindow1.py`（界面定义 + 控件 + 对话框 + 整套应用逻辑）。
现在按「依赖单向」拆分，界面外观没有改动：

```
ui_mainwindow1.py                     11 行：入口（调 Window.app.run()：建 QApplication → build_app → exec）
Window/app.py                        ~790 行：应用装配 build_app()/run()，把下面这些连起来
Window/widgets/timeline_widget.py   ~1650 行：时间线控件（标尺/片段/标记点/工作区/右键菜单）
Window/widgets/{asset_list,preview_view,dock_maximizer}.py
Window/dialogs/{settings,error,render,new,folder}_dialog.py
Window/ui/{mainwindow,setting,render,error,plugin,script,about}_ui.py   生成物
Window/formatting.py                  时间码格式化（纯字符串，不依赖 Qt 对象）
```

依赖方向：`ui_mainwindow1` → `Window.app` → `Window.widgets` / `Window.dialogs` →
`Window.formatting` / `Language` / `timeline_model`。**没有互相 import 打结**，
控件与对话框都不依赖主窗口（逻辑与界面分离）。

测试也随之变化：不再用 `runpy` 运行入口文件、也不给 `QApplication.exec` 打桩，
改为直接调用 `Window.app.build_app(app)` 取窗口（见 `tests/smoke_test.py` 的 `build_window`）。

## 目录结构

| 路径 | 职责 |
| --- | --- |
| `ui_mainwindow1.py` | **入口**（11 行）：只调用 `Window.app.run()`，由它建 `QApplication`、装配窗口并进入事件循环。文件名保留是为了 Nuitka 打包脚本与既有习惯 |
| `Window/app.py` | 应用装配：`build_app(app)` 建窗口并接好所有动作，`run(argv)` 进事件循环 |
| `Window/widgets/` | 控件：时间线、素材列表、预览视口、停靠面板最大化 |
| `Window/dialogs/` | 五个窗口：设置 / 错误详情 / 导出设置 / 新建（`File > New`）/ 插件与脚本（导出进度用 Qt 的 `QProgressDialog`） |
| `Window/ui/` | `.ui` 源与生成物。`mainwindow_ui.py` 是**固定的**主窗口界面（不要从 `mainwindow.ui` 重新生成，那份 `.ui` 落后于它） |
| `Window/formatting.py` | 时间码格式化（纯字符串） |
| `timeline_model.py` | 时间线数据层（轨道 / 片段 / 标记点 / 帧↔毫秒换算） |
| `project_file.py` | 工程 TOML 读写（原子写盘 + 容错） |
| `render.py` | 时间线求值与音频混音（预览与导出共用） |
| `export.py` | 导出管线：导帧 → 编码，断点续传与取消 |
| `ffmpeg_bridge/` | FFmpeg 解码 / 编码桥接层（C++ DLL + ctypes 封装） |
| `Language/` | `.lang` 翻译文件与加载器，**界面文案的唯一来源** |
| `Settings/` | 设置读写（`settings.toml`，原子写盘）：界面语言、时间线显示与吸附、导出编码器与音频开关、最近打开的 10 个工程（`[recent] projects`，TOML 数组） |
| `Plugin/` | 插件目录（本版只列文件，不加载；接口排 v0.7.0） |
| `Script/` | 脚本目录（本版只列文件，不执行；接口排 v0.8.0） |
| `third_party/` | 第三方头文件与导入库（重建 ffmpeg_bridge 用） |
| `c_ui/` | **实验性** C 界面（Nuklear + SDL2），**不纳入发布范围** |
| `tests/` | 七份自检：界面冒烟 / 时间线 / 渲染器 / 导出 / 语言模块 / 数据层 / 路径卫生 |
| `docs/` | 发布说明、干净室记录等文档 |
| `prompt.txt` | 项目约束文档（最高优先级） |
| `TODO.md` | 任务清单与进度 |

## 第三方与许可证

- 本项目：**MIT**，见 `LICENSE`。
- **PySide6 / Qt 6**：多重许可 `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`，
  本项目选择 **LGPL-3.0** 分支（动态链接）。分发时须随附 LGPLv3 文本与版权声明、
  提供对应源码获取途径、并保证 Qt 库可被用户替换。
- **FFmpeg**（`ffmpeg_bridge/bin/` 下的共享库）：按其自身的 LGPL 约定随包附带声明。
- 发布包内不得混入 GPL-only 的 Qt 附加模块（如 QtCharts / QtDataVisualization）。

## 代码风格约定

- **不留文件头注释**：源文件不写「模块说明」那种整段头注释（`.py` 不写模块 docstring、`.cpp` 不写文件头注释块），
  文件直接从 `# -*- coding: utf-8 -*-` / `#include` 开始；要说明的内容写在类与函数自己的 docstring 上。
- **注释中英对照**：中文一行、英文一行（`# 中文` 换行 `# English`）；跟在代码后面的短注释写成 `# 中文 / English`；
  docstring 先原样放中文，空一行后接一个 `English:` 段。
- **日志用英文**：`log.info/debug/warning/error` 的格式串一律是英文（控制台面向开发者，
  不受 `.lang` 管辖）；界面可见文案仍然只能来自 `Language/*.lang`。
- 异常消息与 `print(...)`（自检脚本的输出）不属于日志，保持中文。

## 后续计划

- Vulkan → DirectX 11 → OpenGL 三级降级（v0.4.0）。
- 插件接口（v0.7.0）与脚本接口（v0.8.0）。
