import os
import requests
from urllib.parse import urljoin
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import yt_dlp

app = FastAPI(title="yt-dlp Stream Proxy API")

# 1. CORSを許可（Webプレイヤーからのクロスドメイン再生エラーを回避）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def normalize_url(input_str: str) -> str:
    """入力された文字列がURLか動画IDかを判定し、適切なYouTube URLを返す"""
    input_str = input_str.strip()
    if input_str.startswith("http://") or input_str.startswith("https://"):
        return input_str
    return f"https://www.youtube.com/watch?v={input_str}"

def rewrite_m3u8_urls(m3u8_text: str, base_url: str) -> str:
    """m3u8 内の相対パスをすべて絶対パス(URL)に変換する"""
    lines = m3u8_text.splitlines()
    rewritten_lines = []
    for line in lines:
        line_str = line.strip()
        # コメント行や空行、すでに絶対URLのものはそのまま
        if not line_str or line_str.startswith("#") or line_str.startswith("http://") or line_str.startswith("https://"):
            rewritten_lines.append(line)
        else:
            # 相対パスを絶対URLに変換
            rewritten_lines.append(urljoin(base_url, line_str))
    return "\n".join(rewritten_lines)

@app.get("/")
def read_root():
    return {
        "status": "online",
        "message": "yt-dlp API is running on Render!",
        "usage": "/playlist.m3u8?url=<URL_OR_ID> または /player?url=<URL_OR_ID>"
    }

@app.get("/info")
def get_info(url: str):
    """動画情報と直リンク・必須ヘッダーをJSONで返す（転送量: 数KB）"""
    target_url = normalize_url(url)
    ydl_opts = {
        'format': 'best',
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            return JSONResponse(content={
                "title": info.get("title"),
                "duration": info.get("duration"),
                "url": info.get("url"),
                "headers": info.get("http_headers", {}),
                "is_live": info.get("is_live", False)
            })
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/playlist.m3u8")
def get_m3u8(url: str):
    """.m3u8 プレイリストを取得・書き換えて返す（転送量: 数KB）"""
    target_url = normalize_url(url)
    
    # HLS(m3u8)形式を優先的に取得するためのフォーマット指定
    ydl_opts = {
        'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            
            # manifest_url（生hls/m3u8 URL）が存在すればそれを優先
            direct_url = info.get('manifest_url') or info.get('url')
            headers = info.get('http_headers', {})

        if not direct_url:
            raise HTTPException(status_code=404, detail="Direct URL not found")

        # HLS (.m3u8) 形式の場合
        if ".m3u8" in direct_url or info.get("is_live"):
            # yt-dlp 指定の User-Agent などのヘッダーを付与してリクエスト
            res = requests.get(direct_url, headers=headers, timeout=10)
            if res.status_code != 200:
                raise HTTPException(status_code=res.status_code, detail="Failed to fetch m3u8 playlist")

            # 相対パスが含まれている場合は絶対URLに書き換え
            m3u8_content = rewrite_m3u8_urls(res.text, direct_url)
            
            return Response(
                content=m3u8_content, 
                media_type="application/vnd.apple.mpegurl",
                headers={"Access-Control-Allow-Origin": "*"}
            )
        else:
            # プログレッシブ MP4 などの場合は擬似 M3U8 に変換
            m3u8_content = f"""#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:{int(info.get('duration', 3600))}
#EXTINF:{info.get('duration', 0.0)},
{direct_url}
#EXT-X-ENDLIST
"""
            return Response(
                content=m3u8_content, 
                media_type="application/vnd.apple.mpegurl",
                headers={"Access-Control-Allow-Origin": "*"}
            )
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/player")
def get_player(url: str):
    """動作確認用：HLS.js を組み込んで .m3u8 でも直接再生できるプレイヤー"""
    target_url = normalize_url(url)
    ydl_opts = {
        'format': 'best',
        'quiet': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            title = info.get('title', 'Video Player')

        # プロキシ自身の /playlist.m3u8 エンドポイントを参照するように設定
        m3u8_proxy_url = f"/playlist.m3u8?url={url}"

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{title}</title>
    <script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
    <style>
        body {{ font-family: sans-serif; background: #121212; color: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
        video {{ width: 85%; max-width: 800px; border-radius: 8px; box-shadow: 0 4px 20px rgba(0,0,0,0.5); }}
        h1 {{ font-size: 1.1rem; margin-bottom: 1rem; color: #eee; text-align: center; }}
    </style>
</head>
<body>
    <h1>{title}</h1>
    <video id="video" controls autoplay></video>
    <script>
        var video = document.getElementById('video');
        var videoSrc = '{m3u8_proxy_url}';

        if (Hls.isSupported()) {{
            var hls = new Hls();
            hls.loadSource(videoSrc);
            hls.attachMedia(video);
        }} else if (video.canPlayType('application/vnd.apple.mpegurl')) {{
            // SafariなどのネイティブHLS対応ブラウザ
            video.src = videoSrc;
        }}
    </script>
</body>
</html>
"""
        return Response(content=html_content, media_type="text/html")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
