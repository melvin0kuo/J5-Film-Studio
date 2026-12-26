# 上游專案與權利範圍

本專案由 [melvin0kuo](https://github.com/melvin0kuo) 維護。下列作品的權利歸各自作者。根目錄的非商用條款僅適用於本專案有權授權的原創部分。

## Nikon 與 XCQi

Nikon 1 J5 原廠韌體著作權歸 Nikon。本專案與 Nikon 無隸屬或背書關係。
J5 選單整合以 [XCQi 的 Nikon-1-custom-firmware](https://github.com/XCQi/Nikon-1-custom-firmware) 的 [J5 C1.01 patched v11.1](https://github.com/XCQi/Nikon-1-custom-firmware/releases/tag/j5-patched-v11.1) 為外部基底，參考其[開發筆記](https://github.com/XCQi/Nikon-1-custom-firmware/blob/main/docs/DEVELOPMENT.md)。日版語言選單修正及測試由 [Kai Chang / lcat2000](https://github.com/lcat2000/nikon1-zhtw-language-patch) 貢獻。

容器表格來源為 Simeon Pilgrim 等貢獻者的 [nikon-firmware-tools](https://github.com/simeonpilgrim/nikon-firmware-tools) 中的 Firmware1.cs。未確認 XCQi 或該工具的通用再散布授權，故不附上游原始檔、韌體、還原包或模板。使用者須自行確認權利。署名本身不授予散布權。

## M-Film 與 Magic Lantern

底片架設計與主機端繪圖來自 HNGSeries 及貢獻者的 [M-Film](https://github.com/HNGSeries/mfilm-canon-film-simulation/tree/cf36cfcfda90f1707e58170533bc5f2714a5f944)，原作建立於 Magic Lantern。參閱[原作授權](https://github.com/HNGSeries/mfilm-canon-film-simulation/blob/cf36cfcfda90f1707e58170533bc5f2714a5f944/LICENSE)及[第三方聲明](https://github.com/HNGSeries/mfilm-canon-film-simulation/blob/cf36cfcfda90f1707e58170533bc5f2714a5f944/THIRD_PARTY.md)。

以下兩個主機端轉接程式直接引用外部 fos_shelf.c，由 melvin0kuo 於 2026 年為 J5 加入專屬罐標及畫格匯出，依 [GPL-2.0-only](LICENSES/GPL-2.0.txt) 提供，可依 GPL 商用。

- [主線轉接程式](menu-experiment/film-shelf-prototype/stage-export.c)
- [實驗分支轉接程式](menu-experiment/hw-pc-branch/stage-export.c)

未附 Canon 程式、上游字型、罐標圖像、產生的畫格或編譯後的轉接程式。若散布 GPL 程式的修改版或執行檔，應依 GPL 保留聲明、標記修改日期並履行對應原始碼義務。不得將本專案的非商用限制加在 GPL 涵蓋的作品上。此處不授權把條款不相容的程式合併後散布。

## 色表與字型

色彩實驗曾使用 M-Film 轉製自 Andrea Volpato 的 [spektrafilm](https://github.com/andreavolpato/spektrafilm) 色表。原始描述檔與衍生色表依 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 及[原作者聲明](https://github.com/andreavolpato/spektrafilm/blob/main/SPEKTRAFILM_LICENSE.txt) 處理。散布改作時保留作者、來源、授權、修改者與變更說明，並依相同條款分享。此處不附色表。外部繪圖流程使用 Barlow 字型，依原作所附 SIL Open Font License 1.1 處理。
