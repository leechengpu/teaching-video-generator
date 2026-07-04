# 範例

## water_states.json —〈水的三態〉國小自然

一支示範用的三場景教學影片腳本，涵蓋三種寫法：

- 第 1 景：`narration`（單人旁白）＋ `bullets`
- 第 2 景：`dialog`（師生對話，自動配兩個聲音）
- 第 3 景：`quote`（金句大字）＋ `narration`

跑：

```bash
python3 ../scripts/make_video.py water_states.json
```

會在當前目錄產生 `水的三態_教學影片.mp4`。第一次沒設 `GOOGLE_API_KEY` 時投影片是白底排版；設好金鑰重跑會自動補上手繪插圖，快取在 `水的三態_教學影片_slides/`。

想改成你自己的主題：複製這份 JSON，改 `title_zh`、每景的 `image_prompt` 與旁白即可。撰寫心法見專案根目錄的 [SKILL.md](../SKILL.md)。
