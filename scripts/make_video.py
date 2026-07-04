#!/usr/bin/env python3
"""知識流工作法 · 教學影片生成器 v3（小金手繪風視覺版）

用法:
  python3 make_video.py <spec.json>

v3 新增（參考蝦說 AI 小金老師開源配方 github.com/speechlab0210/video-production-skill）:
  - scenes[].image_prompt: 每景一段「手繪教學風」中文生圖 prompt →
    用 Gemini 影像模型生成整張投影片（白底手繪、一張一個視覺比喻場景）
  - 生圖快取在 <output同名>_slides/sNN.png：重跑同指令只補缺的圖（額度 429 自動退回極簡白版）
  - 句級字幕自動燒錄在底部 140px 白帶（用產線自己的拼接時間軸，零漂移）
  - scenes[].image: 也可直接指定現成圖片路徑
  - 沒圖時的 fallback = 白底極簡排版（不再是深藍條列風）

spec.json 範例:
{
  "output": "/path/to/output.mp4",
  "voice": "zh-TW-YunJheNeural",           // 主聲；voice_alt 對話第二聲（省略自動配）
  "rate": "-2%", "bgm": true, "tts_fixes": {"5E": "五 E"},
  "subtitles": true,                        // 句級字幕（預設開）
  "mascot": "戴圓框眼鏡的可愛藍色小浪花",   // 生圖吉祥物（可省略）
  "title_zh": "主題", "author": "",
  "scenes": [
    { "title": "水去哪裡了？",
      "image_prompt": "標題（左上加底線）：「水去哪裡了？」。中央手繪操場水漥、太陽、向上蒸發波浪線…",
      "narration": "旁白稿…" },
    { "title": "快問快答", "image_prompt": "…",
      "dialog": [["師","…"],["生","…"]] },
    { "title": "沒生圖的景", "bullets": ["重點"], "narration": "…" }   // fallback 白版
  ]
}

聲音層（v2 起）: 逐句停頓 / dialog 雙聲 / BGM 閃避 / chime / loudnorm /
tts_fixes 改音表 / AZURE_SPEECH_KEY 自動用 Azure 官方聲（缺 key 退 edge-tts）
"""
import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from moviepy import ImageClip, AudioFileClip, CompositeVideoClip, concatenate_videoclips

W, H = 1920, 1080
BAND_H = 140                 # 底部字幕帶
CONTENT_H = H - BAND_H

WHITE = (255, 255, 255)
INK   = (25, 25, 25)         # 近黑
GRAY  = (120, 128, 134)
RED   = (196, 30, 58)        # 手繪風強調紅

FONT_BOLD = "/System/Library/Fonts/STHeiti Medium.ttc"
FONT_REG  = "/System/Library/Fonts/STHeiti Light.ttc"

# ---------- 聲音層參數 ----------
GAP_SENT   = 0.35
GAP_TURN   = 0.55
SCENE_LEAD = 0.25
SCENE_TAIL = 0.70
SENT_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"cmd failed: {' '.join(cmd[:6])}...\n{r.stderr.decode()[-800:]}")
    return r


def wav_dur(p):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)])
    return float(r.stdout.decode().strip())


def split_sentences(t):
    return [s.strip() for s in SENT_RE.findall(str(t)) if s.strip()]


def apply_fixes(text, fixes):
    for k, v in (fixes or {}).items():
        text = text.replace(k, v)
    return text


# ---------- TTS（Azure 優先 / edge 退援）----------
AZ_KEY    = os.environ.get("AZURE_SPEECH_KEY", "")
AZ_REGION = os.environ.get("AZURE_SPEECH_REGION", "eastasia")
G_KEY     = os.environ.get("GOOGLE_API_KEY", "")
_azure_down = False


def tts_azure(text, voice, rate, out_path):
    from xml.sax.saxutils import escape
    ssml = (f"<speak version='1.0' xml:lang='zh-TW'><voice name='{voice}'>"
            f"<prosody rate='{rate}'>{escape(text)}</prosody></voice></speak>")
    req = urllib.request.Request(
        f"https://{AZ_REGION}.tts.speech.microsoft.com/cognitiveservices/v1",
        data=ssml.encode("utf-8"), method="POST",
        headers={"Ocp-Apim-Subscription-Key": AZ_KEY,
                 "Content-Type": "application/ssml+xml",
                 "X-Microsoft-OutputFormat": "audio-24khz-96kbitrate-mono-mp3",
                 "User-Agent": "knowflow-video"})
    with urllib.request.urlopen(req, timeout=30) as r:
        audio = r.read()
    if not audio:
        raise RuntimeError("empty audio")
    with open(out_path, "wb") as f:
        f.write(audio)


async def tts(text, voice, rate, out_mp3, engine="edge"):
    global _azure_down
    if engine == "azure" and not _azure_down:
        try:
            await asyncio.to_thread(tts_azure, text, voice, rate, out_mp3)
            return
        except Exception as e:
            _azure_down = True
            print(f"    ⚠️ Azure TTS 失敗（{e}），整場退回 edge-tts")
    await edge_tts.Communicate(text, voice, rate=rate).save(out_mp3)


def to_wav(src, dst):
    run(["ffmpeg", "-y", "-i", src, "-ar", "24000", "-ac", "1", dst])


def silence(dur, dst):
    run(["ffmpeg", "-y", "-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=24000:cl=mono", dst])


async def scene_audio(scene, i, voices, rate, fixes, wd, engine="edge"):
    """一個場景 → 逐句 TTS + 停頓 → 一個 wav + 句級時間軸（給字幕用）。"""
    segs = []
    if scene.get("dialog"):
        for sp, line in scene["dialog"]:
            v = voices["main"] if re.search(r"師|旁白", str(sp)) else voices["alt"]
            sents = split_sentences(line)
            for j, s in enumerate(sents):
                segs.append({"v": v, "sp": str(sp), "t": s,
                             "gap": GAP_SENT if j < len(sents) - 1 else GAP_TURN})
    else:
        for s in split_sentences(scene.get("narration", "")):
            segs.append({"v": voices["main"], "sp": None, "t": s, "gap": GAP_SENT})
    if not segs:
        segs = [{"v": voices["main"], "sp": None, "t": scene.get("title", ""), "gap": GAP_SENT}]

    lead_d = 1.1 if i == 0 else SCENE_LEAD
    parts = []
    lead = f"{wd}/s{i:02d}_lead.wav"
    silence(lead_d, lead)
    parts.append(lead)
    t = lead_d
    timed = []
    for k, sg in enumerate(segs):
        mp3 = f"{wd}/s{i:02d}_{k:02d}.mp3"
        wav = f"{wd}/s{i:02d}_{k:02d}.wav"
        await tts(apply_fixes(sg["t"], fixes), sg["v"], rate, mp3, engine)
        to_wav(mp3, wav)
        d = wav_dur(wav)
        timed.append({"start": t, "end": t + d, "text": sg["t"], "sp": sg["sp"]})
        t += d
        parts.append(wav)
        g = f"{wd}/s{i:02d}_{k:02d}g.wav"
        silence(sg["gap"], g)
        parts.append(g)
        t += sg["gap"]
    tail = f"{wd}/s{i:02d}_tail.wav"
    silence(SCENE_TAIL, tail)
    parts.append(tail)

    lst = f"{wd}/s{i:02d}.txt"
    with open(lst, "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    out = f"{wd}/s{i:02d}.wav"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out])
    return out, timed


# ---------- 生圖投影片（小金 Path A，本地化：Gemini 影像模型）----------
IMG_MODELS = ["gemini-3.1-flash-image", "gemini-3-pro-image", "gemini-2.5-flash-image"]

DEFAULT_STYLE = ("模仿大學教授的手繪教學投影片風格。純白背景、乾淨簡潔、學術手繪風；"
                 "標題用粗黑體繁體中文放左上角、下面一條黑色底線；黑色細實線箭頭表示流程；大量留白。"
                 "人物一律用簡單的圓頭火柴人，不要任何真人臉孔。"
                 "畫面右下角有一隻小小的吉祥物：{mascot}。"
                 "不要：3D、Pixar、anime、霓虹、漸層、寫實風、現代 flat UI。"
                 "所有中文字必須完全正確、清楚可讀、不可有亂碼或錯字。數字要正確。")


def gen_slide_image(prompt, out_path):
    if not G_KEY:
        return False, "無 GOOGLE_API_KEY"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"],
                             "imageConfig": {"aspectRatio": "16:9"}}
    }).encode()
    last = ""
    for model in IMG_MODELS:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={G_KEY}",
            data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                d = json.load(r)
            for p in d["candidates"][0]["content"]["parts"]:
                if "inlineData" in p:
                    with open(out_path, "wb") as f:
                        f.write(base64.b64decode(p["inlineData"]["data"]))
                    return True, model
            last = f"{model}: no image part"
        except urllib.error.HTTPError as e:
            last = f"{model}: HTTP {e.code}"
            if e.code not in (429, 500, 502, 503):
                break
        except Exception as e:
            last = f"{model}: {e}"
    return False, last


def compose_slide_from_image(img_path, out_png):
    """AI 生成圖 → 縮放置中貼到 1920×1080 白畫布（底部保留字幕帶）。"""
    canvas = Image.new("RGB", (W, H), WHITE)
    img = Image.open(img_path).convert("RGB")
    max_w, max_h = W - 40, CONTENT_H - 10
    ratio = min(max_w / img.width, max_h / img.height)
    nw, nh = int(img.width * ratio), int(img.height * ratio)
    img = img.resize((nw, nh), Image.LANCZOS)
    canvas.paste(img, ((W - nw) // 2, (CONTENT_H - nh) // 2))
    canvas.save(out_png)


# ---------- 白底極簡 fallback（無圖時；純排版、不自繪插圖）----------
def make_slide_plain(scene, idx, total, out, title_zh="", author=""):
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    f_num = ImageFont.truetype(FONT_REG, 32)
    d.text((1720, 56), f"{idx+1:02d} / {total:02d}", font=f_num, fill=GRAY)

    f_title = ImageFont.truetype(FONT_BOLD, 84)
    d.text((120, 70), scene["title"], font=f_title, fill=INK)
    tw = d.textlength(scene["title"], font=f_title)
    d.rectangle([120, 185, 120 + max(tw, 200), 195], fill=INK)

    if scene.get("subtitle"):
        f_sub = ImageFont.truetype(FONT_REG, 44)
        d.text((124, 225), scene["subtitle"], font=f_sub, fill=GRAY)

    body = scene.get("bullets")
    if scene.get("dialog") and not (body or scene.get("code") or scene.get("quote")):
        body = []
        for sp, txt in scene["dialog"][:4]:
            t = str(txt)
            body.append(f"{sp}：{t[:20]}…" if len(t) > 20 else f"{sp}：{t}")

    if body:
        f_b = ImageFont.truetype(FONT_BOLD, 54)
        n = len(body)
        y0 = max(340, 340 + (5 - n) * 40)
        y = y0
        for b in body:
            d.ellipse([150, y + 22, 178, y + 50], outline=INK, width=5)
            d.text((220, y), b, font=f_b, fill=INK)
            y += 128

    if scene.get("code"):
        box_top = 330
        lines = scene["code"].count("\n") + 1
        box_h = max(220, 100 + lines * 74)
        d.rectangle([130, box_top, 1790, box_top + box_h], outline=INK, width=4)
        f_c = ImageFont.truetype(FONT_REG, 44)
        d.text((180, box_top + 60), scene["code"], font=f_c, fill=INK, spacing=18)

    if scene.get("quote"):
        f_q = ImageFont.truetype(FONT_BOLD, 92)
        qw = d.textlength(scene["quote"], font=f_q)
        d.text(((W - qw) / 2, 440), scene["quote"], font=f_q, fill=INK)
        d.rectangle([(W - qw) / 2, 570, (W + qw) / 2, 578], fill=RED)

    f_wm = ImageFont.truetype(FONT_REG, 26)
    footer = f"{title_zh}  ·  {author}" if title_zh else "知識流工作法"
    d.text((120, CONTENT_H - 48), footer, font=f_wm, fill=GRAY)

    img.save(out)


# ---------- 句級字幕帶 ----------
def wrap_cjk(text, width=26):
    lines, buf = [], ""
    for ch in text:
        buf += ch
        if len(buf) >= width:
            lines.append(buf)
            buf = ""
    if buf:
        lines.append(buf)
    return lines[:2]


def make_sub_png(text, out_path):
    img = Image.new("RGBA", (W, BAND_H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    lines = wrap_cjk(text)
    size = 46 if len(lines) == 1 else 38
    f = ImageFont.truetype(FONT_BOLD, size)
    total_h = len(lines) * (size + 10)
    y = (BAND_H - total_h) // 2
    for ln in lines:
        w_ = d.textlength(ln, font=f)
        d.text(((W - w_) / 2, y), ln, font=f, fill=(35, 35, 35, 255))
        y += size + 10
    img.save(out_path)


# ---------- 聲音後製 ----------
def post_mix(video_in, video_out, dur, bgm=True, bgm_gain=0.10):
    chime = ("aevalsrc='0.28*sin(2*PI*659.25*t)*exp(-3*t)"
             "+0.28*sin(2*PI*880*(t-0.18))*exp(-3*(t-0.18))*gt(t,0.18)':s=44100:d=1.6")
    if bgm:
        pad = (f"aevalsrc='0.20*sin(2*PI*110*t)+0.14*sin(2*PI*164.81*t)"
               f"+0.10*sin(2*PI*220*t)+0.07*sin(2*PI*277.18*t)':s=44100:d={dur:.2f}")
        fc = (f"[1:a]lowpass=f=700,tremolo=f=0.1:d=0.3,volume={bgm_gain}[bgm];"
              "[0:a]asplit=2[vo][sc];"
              "[bgm][sc]sidechaincompress=threshold=0.03:ratio=12:attack=150:release=900[bgmd];"
              "[2:a]volume=0.5[ch];"
              "[vo][bgmd][ch]amix=inputs=3:duration=first:normalize=0,"
              "loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
        cmd = ["ffmpeg", "-y", "-i", video_in, "-f", "lavfi", "-i", pad, "-f", "lavfi", "-i", chime,
               "-filter_complex", fc, "-map", "0:v", "-map", "[aout]",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", video_out]
    else:
        fc = ("[1:a]volume=0.5[ch];"
              "[0:a][ch]amix=inputs=2:duration=first:normalize=0,"
              "loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
        cmd = ["ffmpeg", "-y", "-i", video_in, "-f", "lavfi", "-i", chime,
               "-filter_complex", fc, "-map", "0:v", "-map", "[aout]",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", video_out]
    run(cmd)


def default_alt(main):
    return "zh-TW-HsiaoYuNeural" if "YunJhe" in main else "zh-TW-YunJheNeural"


async def build_video(spec_path):
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    main_v   = spec.get("voice", "zh-TW-YunJheNeural")
    voices   = {"main": main_v, "alt": spec.get("voice_alt") or default_alt(main_v)}
    rate     = spec.get("rate", "-2%")
    bgm      = spec.get("bgm", True)
    bgm_gain = float(spec.get("bgm_gain", 0.10))
    fixes    = spec.get("tts_fixes")
    subs_on  = spec.get("subtitles", True)
    motion   = spec.get("motion", True)   # Ken Burns 緩動：奇偶場景交替推近/拉遠
    mascot   = spec.get("mascot", "戴圓框眼鏡的可愛藍色小浪花")
    style    = spec.get("image_style", DEFAULT_STYLE).replace("{mascot}", mascot)
    output   = spec["output"]
    scenes   = spec["scenes"]
    title_zh = spec.get("title_zh", "")
    author   = spec.get("author", "")

    engine = spec.get("tts_engine", "auto")
    if engine == "auto":
        engine = "azure" if AZ_KEY else "edge"
    print(f"🎙 TTS 引擎: {engine}" + ("（Azure 官方聲，失敗自動退 edge）" if engine == "azure" else "（edge-tts 免費）"))

    slides_dir = os.path.splitext(output)[0] + "_slides"
    os.makedirs(slides_dir, exist_ok=True)
    work_dir = "/tmp/knowflow_video_build"
    os.makedirs(work_dir, exist_ok=True)

    img_fail = ""
    clips = []
    used_ai = 0
    for i, scene in enumerate(scenes):
        png = f"{work_dir}/s{i:02d}_full.png"
        print(f"[{i+1}/{len(scenes)}] TTS(逐句): {scene['title'][:20]}...")
        wav, timed = await scene_audio(scene, i, voices, rate, fixes, work_dir, engine)
        print(f"    → {len(timed)} 句{'（雙聲對話）' if scene.get('dialog') else ''}")

        # 畫面：現成圖 > 生圖(快取) > 白底極簡
        img_path = scene.get("image")
        if not img_path and scene.get("image_prompt"):
            cached = f"{slides_dir}/s{i:02d}.png"
            if os.path.exists(cached):
                img_path = cached
                print("    🖼 用快取生圖")
            elif not img_fail:
                ok, info = gen_slide_image(style + "\n" + scene["image_prompt"], cached)
                if ok:
                    img_path = cached
                    print(f"    🖼 生圖完成（{info}）")
                else:
                    img_fail = info
                    print(f"    ⚠️ 生圖失敗（{info}）→ 本場與後續用白底極簡版；額度回復後重跑同指令會自動補圖")
        if img_path:
            compose_slide_from_image(img_path, png)
            used_ai += 1
        else:
            make_slide_plain(scene, i, len(scenes), png, title_zh, author)

        a = AudioFileClip(wav)
        base = ImageClip(png).with_duration(a.duration)
        if motion:
            z0, z1 = (1.0, 1.045) if i % 2 == 0 else (1.045, 1.0)
            base = (base.resized(lambda t, d=a.duration: z0 + (z1 - z0) * (t / d))
                        .with_position("center"))
        if subs_on:
            layers = [base]
            for k, sg in enumerate(timed):
                sp_png = f"{work_dir}/s{i:02d}_{k:02d}_sub.png"
                label = (sg["sp"] + "：" if sg["sp"] else "") + sg["text"]
                make_sub_png(label, sp_png)
                layers.append(ImageClip(sp_png)
                              .with_start(sg["start"])
                              .with_duration(min(sg["end"] - sg["start"] + 0.3, a.duration - sg["start"]))
                              .with_position((0, CONTENT_H)))
            c = CompositeVideoClip(layers, size=(W, H)).with_duration(a.duration).with_audio(a)
        else:
            c = base.with_audio(a)
        clips.append(c)

    final = concatenate_videoclips(clips, method="compose")
    _outdir = os.path.dirname(output)
    if _outdir:
        os.makedirs(_outdir, exist_ok=True)
    tmp_mp4 = f"{work_dir}/_video_raw.mp4"
    final.write_videofile(tmp_mp4, fps=24, codec="libx264",
                          audio_codec="aac", preset="medium", threads=4)
    print("聲音後製：chime + BGM 閃避 + 響度正規化..." if bgm else "聲音後製：chime + 響度正規化...")
    post_mix(tmp_mp4, output, final.duration, bgm=bgm, bgm_gain=bgm_gain)
    print(f"\n✅ DONE: {output}")
    print(f"⏱️  長度: {final.duration:.1f} 秒｜🖼 AI 投影片 {used_ai}/{len(scenes)} 景" +
          (f"｜⚠️ 生圖中斷：{img_fail}（快取目錄 {slides_dir}）" if img_fail else ""))
    return output


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    asyncio.run(build_video(sys.argv[1]))


if __name__ == "__main__":
    main()
