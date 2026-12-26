# J5 Film Studio

[繁體中文](README.md) · [☕ Ko-fi 自愿打赏](https://ko-fi.com/melvinkuo) · [其他支持方式](SUPPORT.md) · [反馈问题](https://github.com/melvin0kuo/J5-Film-Studio/issues)

面向 **尼康 Nikon 1 J5 C1.01** 的非官方胶片模拟实验。项目包含机内胶片选择界面、色彩与颗粒处理代码，以及用于调整配方的 macOS 编辑器。

> **当前提供研究源码，没有可直接刷入的稳定固件。** 有用户反馈更新后只能看到原机的 Origin 菜单。该问题尚未确认修复。若相机无法启动或进入更新菜单，目前没有经过验证的恢复办法。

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
