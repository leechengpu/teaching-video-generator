# 教學影片自動生成器 · Teaching Video Generator

輸入一份分鏡腳本（JSON），自動產生一支「有**手繪插圖**、**台灣腔語音旁白**、**逐句字幕**、**背景音樂**」的教學影片。全程可在本機執行、免費；雲端語音與生圖為選配。

畫面風格參考台大李宏毅教授的 AI 學生「小金」（YouTube 頻道「蝦說 AI」）——白底手繪、圓頭火柴人、一張投影片講一個比喻，對中小學生特別友善。

> One JSON script → one narrated, subtitled, hand-drawn teaching video. Free & local-first (Traditional Chinese / Taiwan).

---

## 特色

- 🎨 **小金手繪風投影片**：每景一段生圖 prompt，AI 畫成白底手繪投影片；沒有生圖額度時自動退回乾淨的白底排版，影片照樣出得來。
- 🗣️ **台灣腔語音旁白**：預設用免費的 edge-tts（微軟雲端，雲哲/曉臻/曉伊）；設定 Azure 金鑰可換官方聲、更穩定。
- 💬 **逐句字幕**：用產線自己的拼接時間軸燒錄，零漂移；師生對話自動用兩個不同聲音、字幕帶「師：/生：」前綴。
- 🎵 **聲音後製**：開場音、背景音樂在說話時自動變小（sidechain）、EBU R128 響度正規化。
- 📄 **一個腳本一支片**：把分鏡寫成一個 `spec.json`，跑一行指令就出 mp4。

---

## 安裝

```bash
pip3 install edge-tts moviepy pillow
# macOS:
brew install ffmpeg
```

需求：Python 3.9+、FFmpeg。edge-tts 需要網路（呼叫微軟免費雲端語音）。

---

## 快速開始

```bash
python3 scripts/make_video.py examples/water_states.json
```

跑完會在 `examples/water_states.json` 指定的 `output` 路徑產生一支 mp4。第一次沒設生圖金鑰時，投影片是白底排版版；設好金鑰重跑同一份腳本，會自動補上手繪插圖。

---

## 腳本格式（spec.json）

```json
{
  "output": "/path/to/output.mp4",
  "voice": "zh-TW-YunJheNeural",
  "voice_alt": "zh-TW-HsiaoYuNeural",
  "rate": "-2%",
  "bgm": true,
  "subtitles": true,
  "mascot": "戴圓框眼鏡的可愛藍色小浪花",
  "title_zh": "主題",
  "author": "",
  "scenes": [
    {
      "title": "水去哪裡了？",
      "image_prompt": "標題（左上加底線）：「水去哪裡了？」。中央手繪操場水漥、太陽、向上蒸發的波浪線，一個火柴人蹲著看水漥，頭上一個問號。畫面只能出現「水去哪裡了？」這幾個中文字。",
      "narration": "下過雨的操場，總有幾個小水漥。隔天再去看，水漥卻不見了。水去哪裡了？"
    },
    {
      "title": "快問快答",
      "image_prompt": "…（手繪教室，老師與學生對話）…",
      "dialog": [["生", "老師，水變不見，是被太陽吃掉了嗎？"], ["師", "不是喔，水只是換了樣子，變成看不見的水蒸氣。"]]
    },
    {
      "title": "記住這句話",
      "quote": "水不會消失，只是換了樣子",
      "image_prompt": "…（三態循環圖）…",
      "narration": "冰、水、水蒸氣，其實都是同一種東西。溫度改變，樣子就跟著改變。"
    }
  ]
}
```

每個場景放 `narration`（單人旁白）或 `dialog`（師生對話，會自動配兩種聲音），擇一。畫面元素 `bullets` / `code` / `quote` 三選一（生圖失敗時的白底備援畫面）。`image_prompt` 是手繪投影片的生圖描述——[SKILL.md](SKILL.md) 有完整的撰寫心法。

---

## 聲音

| 引擎 | 怎麼開 | 說明 |
|---|---|---|
| **edge-tts**（預設，免費） | 什麼都不用設 | 微軟雲端台灣腔，需網路 |
| **Azure**（選配，更穩定） | 設環境變數 `AZURE_SPEECH_KEY`（＋ `AZURE_SPEECH_REGION`，預設 `eastasia`） | 微軟官方 zh-TW 聲線；失敗自動退回 edge-tts |

聲音：`zh-TW-YunJheNeural`（雲哲，男沉穩）/ `zh-TW-HsiaoChenNeural`（曉臻，女溫柔）/ `zh-TW-HsiaoYuNeural`（曉伊，女活潑）。

---

## 生圖（手繪投影片）

設環境變數 `GOOGLE_API_KEY`（Google Gemini 影像模型），產線會自動把每景的 `image_prompt` 畫成手繪投影片，快取在 `<output同名>_slides/sNN.png`。

- 免費層額度有限；用罄（HTTP 429）時自動退回白底排版，額度恢復後**重跑同一份腳本**會自動補圖。
- 也可以**手動**放圖：把想要的 16:9 投影片存成 `<output>_slides/s00.png`、`s01.png`… 產線就會直接採用（適合改用其他生圖工具，例如 ChatGPT 的 gpt-image）。
- 要重畫某一張，刪掉對應的 `sNN.png` 再跑即可，其他張用快取不重生。

---

## 平台

目前針對 **macOS**（用系統內建的黑體字型 `STHeiti`）。移到其他平台時，把 `scripts/make_video.py` 開頭的 `FONT_BOLD` / `FONT_REG` 換成該系統的中文字型路徑即可。

---

## 授權

MIT License，見 [LICENSE](LICENSE)。歡迎自由使用、修改、散布。

## 致謝

手繪教學風格與「分鏡→旁白→生圖」的方法論，借鏡自蝦說 AI「小金」老師的開源配方（<https://github.com/speechlab0210/video-production-skill>，MIT）。旁白斷句、雙聲對話、字幕零漂移、聲音後製為本專案自行實作。
