# J5 Film Studio

[繁體中文](README.md) · [刷机教程](#刷机教程) · [Ko-fi 自由打赏](https://ko-fi.com/melvinkuo/?kofiwidget=true&hidefeed=true&widget=true&embed=true) · [其他支持方式](SUPPORT.md) · [反馈问题](https://github.com/melvin0kuo/J5-Film-Studio/issues)

面向 **尼康 Nikon 1 J5 C1.01** 的非官方胶片模拟实验。项目包含机内胶片选择界面、色彩与颗粒处理代码，以及用于调整配方的 macOS 编辑器。

> **当前提供研究源码，没有可直接刷入的稳定固件。** 有用户反馈更新后只能看到原机的 Origin 菜单。该问题尚未确认修复。若相机无法启动或进入更新菜单，目前没有经过验证的恢复办法。

## 刷机教程

**仅适用于尼康 Nikon 1 J5 C1.01，并且已取得来源可信、版本匹配的完整 Film 测试包。** GitHub 的 Download ZIP 只含源码。只有源码时请停在这一步。尼康官方更新文件也叫 `J5_0101.bin`，不能只凭文件名判断是否为 Film 版。

### 1. 确认版本并备份

在“设定 → 固件版本”查看机身 C 版本。如果是 1.00，先按[尼康官方说明](https://downloadcenter.nikonimglib.com/en/download/fw/234.html)完成官方更新，再确认版本。充满电池，使用曾在 J5 内格式化的 microSD。先将照片、旧更新文件和整个 `J5FILM/` 备份到电脑，包括个人设置 `STATE.BIN`。格式化会清空存储卡。

### 2. 准备存储卡

在电脑上解压测试包。如果发布者提供 SHA-256，先核对校验值。用读卡器将同一包的 `J5_0101.bin` 和完整的 `J5FILM/` 放在存储卡根目录，与 `DCIM/` 同级。不要多套一层文件夹、混用旧素材或同时放入其他更新文件。以下为三页版示例，各子目录中的文件都要保留。

```text
microSD/
├── J5_0101.bin
└── J5FILM/
    ├── DATA/
    │   ├── SHELF.BIN
    │   └── FILMS.BIN
    ├── S/
    └── LUTS/
```

### 3. 在机身更新

1. 安全弹出存储卡，关机插卡后再开机。
2. 进入“设定 → 固件版本 → 更新”，核对屏幕提示后确认。如果没有“更新”，先检查机型、目录和扩展名，切勿改名强刷。
3. **更新期间切勿关机、拔卡或取出电池。** 等相机明确提示完成，再按提示关机。
4. 取卡接回电脑，只删除卡根目录的 `J5_0101.bin`。保留 `J5FILM/`，安全弹出后插回相机。

### 4. 检查 Film 菜单

开机进入“设定 → Film”，用转盘选择胶片并按 OK 确认。版本可能仍显示 C1.01。如果只看到 Origin，先检查卡上素材是否完整、与更新包同版。换卡时也要复制整个 `J5FILM/`。仍有异常请停止重复刷机，反馈测试包版本和画面。

**恢复原厂功能**需要更新菜单仍能正常使用。先停止间隔拍摄并将间隔设回至少 5 秒，再按 [XCQi v11.1 还原说明](https://github.com/XCQi/Nikon-1-custom-firmware/releases/tag/j5-patched-v11.1) 使用 `J5_0101_stock_restore.bin`。此方法无法救援不能开机的机身。

## 想了解哪些功能？

| 功能 | 源码 |
| --- | --- |
| 三页十二款风格、触控切换、暗房微调、日期印记与 SD 卡设置 | [机内界面](menu-experiment/film-shelf-prototype/) |
| 调整色彩配方、预览效果 | [Mac 编辑器](menu-experiment/film-studio/) |
| 色彩表、菜单布局、拍摄流程测试 | [开发与验证工具](menu-experiment/) |

## 下载和离线测试

[下载主分支源码 ZIP](https://github.com/melvin0kuo/J5-Film-Studio/archive/refs/heads/main.zip)。解压后进入项目根目录。使用 Python 3.11 和支持 ARM 目标的 Clang，在 macOS 或 Linux 终端运行以下命令。

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python compile_helper.py
python -m unittest -v test_film_helper
```

测试只在电脑上模拟色彩处理函数，无需相机。完整构建还需要自行合法取得原厂固件、XCQi v11.1 基底、模板和外部绘图资源。详见[构建说明](README.md#完整建置所需外部資料)。

## 转载与修改

© 2026 melvin0kuo。项目原创部分允许非商业使用、修改和分享。公开修改版时请保留[许可证](LICENSE)，注明原作者、项目链接、修改者、修改日期及变更内容。禁止未经书面许可的商业使用，包括付费代刷。

> 本作品修改自 [J5 Film Studio by melvin0kuo](https://github.com/melvin0kuo/J5-Film-Studio)。

感谢 XCQi、Kai Chang、HNGSeries 和其他上游作者。两个 stage-export.c 文件采用 GPL-2.0，第三方内容按各自许可处理。详见[来源与授权说明](THIRD_PARTY.md)。

---

<p align="right">
  <a href="https://ko-fi.com/melvinkuo/?kofiwidget=true&amp;hidefeed=true&amp;widget=true&amp;embed=true"><img src="docs/kofi3.png" width="144" alt="Ko-fi 自由打赏 · Buy me a coffee"></a>
</p>
