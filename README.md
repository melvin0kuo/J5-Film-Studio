# J5 Film Studio

[简体中文](README.zh-CN.md) · [☕ Ko-fi 自由打賞](https://ko-fi.com/melvinkuo) · [其他支持方式](SUPPORT.md) · [回報問題](https://github.com/melvin0kuo/J5-Film-Studio/issues)

為 Nikon 1 J5 C1.01 開發的非官方底片風格實驗。從機身 Film 選單瀏覽三頁共十二款風格，調整色彩、顆粒與日期印記。另有 macOS 編輯器，可預覽及編輯自訂配方。

**目前提供研究原始碼。** 曾有實機更新後只顯示原生 Origin 選單的回報，目前沒有確認此版本已修復。離線測試無法保證機身可開機、選單可用或 NEF 處理結果。若相機無法進入更新選單，沒有已驗證的復原方式。請勿把建置產物直接當成穩定更新檔。

## 從哪裡開始

| 目錄 | 用途 |
| --- | --- |
| [底片架與機身介面](menu-experiment/film-shelf-prototype/) | 輪播、觸控、Darkroom、色表、顆粒、日期與 SD 設定 |
| [Film Studio](menu-experiment/film-studio/) | Swift 編輯器與預覽工具，目標為 Apple Silicon、macOS 14 以上 |
| [選單與測試](menu-experiment/) | 色彩表格、選單配置與拍攝流程模擬 |
| [硬體 Picture Control 實驗](menu-experiment/hw-pc-branch/) | 獨立實驗版本，請與主線分開使用 |

根目錄的 build_film.py 是早期暖色實驗。完整底片架的封裝入口為 film-shelf-prototype 下的 stage_package.py。各腳本內的歷史版號不代表正式發行版本。

## 不需要相機的快速測試

準備 Python 3.11 和支援 ARM 目標的 Clang。macOS 可使用 Xcode Command Line Tools。在專案根目錄執行以下指令。

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python compile_helper.py
python -m unittest -v test_film_helper
python menu-experiment/film-shelf-prototype/stage_package.py --help
```

測試會編譯小型色彩處理函式，並以 Unicorn 驗證其行為。這些指令不連線相機，也不會產生完整更新檔。

## 完整建置所需外部資料

請先閱讀[上游來源與授權](THIRD_PARTY.md)。基於權利與隱私考量，倉庫不含 Nikon 韌體、XCQi 映像、私人的樣本照片、色表檔、模板或記憶卡內容。完整建置需要自行合法取得符合校驗值的材料。

- 根目錄需有 J5_0101.bin、J5_0101.decoded.bin 和 Firmware1.cs。upstream 目錄需放入 XCQi 的 J5_0101_patched_v11.1.bin 與 SHA256SUMS.txt。
- build_style_tables.py 產生選單色彩資料。film-studio/prepare_template.py 用於準備本機模板。編輯器另需自備 Reference.jpg。
- 底片架封裝需要模板及外部 M-Film 原始碼，版本固定在 [cf36cfc](https://github.com/HNGSeries/mfilm-canon-film-simulation/tree/cf36cfcfda90f1707e58170533bc5f2714a5f944)。主機端繪圖另需 make、C 編譯器及上游建置依賴。

## 使用與修改

© 2026 [melvin0kuo](https://github.com/melvin0kuo)。依[非商用署名授權](LICENSE)，可免費使用、修改及分享本專案原創部分。販售、付費代刷、商業搭售及其他商用須事先取得書面許可。請保留授權與著作權聲明，修改檔案時加註變更，分享時在 README 或隨附文件清楚署名，例如下文。

> 本作品修改自 [J5 Film Studio by melvin0kuo](https://github.com/melvin0kuo/J5-Film-Studio)。修改者 ○○，日期 YYYY-MM-DD，變更內容為 ○○。

感謝 XCQi 的 J5 韌體基底、Kai Chang 的語言修正、HNGSeries 的 M-Film 與其他上游貢獻者。兩個 stage-export.c 依 GPL-2.0 提供，第三方權利與例外詳見[來源聲明](THIRD_PARTY.md)。商用授權洽詢可透過 [GitHub Issues](https://github.com/melvin0kuo/J5-Film-Studio/issues) 聯絡，請勿公開個資。
