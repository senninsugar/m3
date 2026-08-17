import os
import requests
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import yt_dlp

app = FastAPI(title="yt-dlp Stream Proxy API")

# CORS（オリジン間リソース共有）の設定を追加
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # すべてのドメインからのリクエストを許可
    allow_credentials=True,
    allow_methods=["*"],  # すべてのHTTPメソッド（GET等）を許可
    allow_headers=["*"],  # すべてのヘッダーを許可
)

@app.get("/")
def read_root():
    return {
        "status": "online",
        "message": "yt-dlp API is running on Render!",
        "usage": "/playlist.m3u8?url=<YOUTUBE_URL> または /m3u8/<video_id> または /player?url=<YOUTUBE_URL>"
    }

@app.get("/info")
def get_info(url: str):
    """動画情報と直リンク・必須ヘッダーをJSONで返す（転送量: 数KB）"""
    ydl_opts = {
        'format': 'best',
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return JSONResponse(content={
                "title": info.get("title"),
                "duration": info.get("duration"),
                "url": info.get("url"),
                "headers": info.get("http_headers", {}),
                "is_live": info.get("is_live", False)
            })
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/stream/{video_id}")
def stream_by_id(video_id: str):
    """動画IDからCookie情報と直リンクURLを取得してレスポンスを返す"""
    url = f"https://www.youtube.com/watch?v={video_id}"
    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            headers = info.get('http_headers', {})
            cookie_info = headers.get('Cookie', info.get('cookies', ''))

            return JSONResponse(content={
                "video_id": video_id,
                "title": info.get("title"),
                "url": info.get("url"),
                "cookies": cookie_info,
                "headers": headers,
                "user_agent": headers.get("User-Agent", "")
            })
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/m3u8/{video_id}")
def get_m3u8_by_id(video_id: str):
    """動画IDからYouTube公式のmanifest.googlevideo.com等のm3u8 URLを探して返す"""
    url = f"https://www.youtube.com/watch?v={video_id}"
    
    # iOSクライアントを指定することで HLS (m3u8) 形式のマニフェストURLを優先取得する
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'extractor_args': {
            'youtube': {
                'player_client': ['ios', 'mweb']
            }
        }
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            headers = info.get('http_headers', {})
            cookie_info = headers.get('Cookie', info.get('cookies', ''))

            m3u8_url = None

            # 1. manifest_url から取得を試みる
            if info.get('manifest_url'):
                m3u8_url = info.get('manifest_url')

            # 2. フォーマット一覧の中から manifest.googlevideo.com または m3u8 プロトコルを優先検索
            if not m3u8_url:
                formats = info.get('formats', [])
                
                # 最優先: manifest.googlevideo.com を含む URL
                for fmt in formats:
                    fmt_url = fmt.get('url', '')
                    if "manifest.googlevideo.com" in fmt_url:
                        m3u8_url = fmt_url
                        break

                # 次点: プロトコルが m3u8 / m3u8_native の URL
                if not m3u8_url:
                    for fmt in formats:
                        fmt_url = fmt.get('url', '')
                        protocol = fmt.get('protocol', '')
                        if protocol in ['m3u8', 'm3u8_native'] or '.m3u8' in fmt_url:
                            m3u8_url = fmt_url
                            break

            # 3. それでも見つからない場合のフォールバック（プロキシ生成URL）
            if not m3u8_url:
                m3u8_url = f"/playlist.m3u8?url={url}"

            return JSONResponse(content={
                "video_id": video_id,
                "title": info.get("title"),
                "url": info.get("url"),
                "m3u8_url": m3u8_url,
                "cookies": cookie_info,
                "headers": headers,
                "user_agent": headers.get("User-Agent", ""),
                "is_live": info.get("is_live", False)
            })
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/playlist.m3u8")
def get_m3u8(url: str):
    """.m3u8 プレイリストのテキストのみを取得・書き換えて返す（転送量: 数KB）"""
    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'quiet': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            direct_url = info.get('url')
            headers = info.get('http_headers', {})

        if not direct_url:
            raise HTTPException(status_code=404, detail="Direct URL not found")

        # HLS(.m3u8)形式の場合、プレイリストテキストを直接転送
        if ".m3u8" in direct_url or info.get("is_live"):
            res = requests.get(direct_url, headers=headers)
            return Response(content=res.text, media_type="application/x-mpegURL")
        else:
            # プログレッシブMP4の場合はM3U8互換にラップして出力
            m3u8_content = f"""#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:{int(info.get('duration', 3600))}
#EXTINF:{info.get('duration', 0.0)},
{direct_url}
#EXT-X-ENDLIST
"""
            return Response(content=m3u8_content, media_type="application/x-mpegURL")
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/player")
def get_player(url: str):
    """動作確認用：ブラウザで開くだけで直接テスト再生できる軽量プレイヤー"""
    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'quiet': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            direct_url = info.get('url')
            title = info.get('title', 'Video Player')

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{title}</title>
    <style>
        body {{ font-family: sans-serif; background: #121212; color: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
        video {{ width: 85%; max-width: 800px; border-radius: 8px; box-shadow: 0 4px 20px rgba(0,0,0,0.5); }}
        h1 {{ font-size: 1.1rem; margin-bottom: 1rem; color: #eee; text-align: center; }}
    </style>
</head>
<body>
    <h1>{title}</h1>
    <video controls autoplay src="{direct_url}"></video>
</body>
</html>
"""
        return Response(content=html_content, media_type="text/html")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
