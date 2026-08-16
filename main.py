import os
import requests
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import HTMLResponse, JSONResponse
import yt_dlp

app = FastAPI(title="yt-dlp Stream Proxy API with Player & Quality Control")


def normalize_url(input_str: str) -> str:
    """入力された文字列がURLか動画IDかを判定し、適切なYouTube URLを返す"""
    input_str = input_str.strip()
    if input_str.startswith("http://") or input_str.startswith("https://"):
        return input_str
    return f"https://www.youtube.com/watch?v={input_str}"


def build_format_string(quality: str) -> str:
    """指定された画質文字列から yt-dlp 形式のフォーマット指定子を生成"""
    quality_map = {
        "1080p": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]/best",
        "720p": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best",
        "480p": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480]/best",
        "360p": "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/best[height<=360]/best",
        "worst": "worst[ext=mp4]/worst",
        "best": "best[ext=mp4]/best",
    }
    return quality_map.get(quality, "best[ext=mp4]/best")


@app.get("/")
def read_root():
    return {
        "status": "online",
        "message": "yt-dlp API is running!",
        "ui": "/ui (Webプレイヤー兼検索画面)",
        "endpoints": [
            "/search?q=<KEYWORD>",
            "/info?url=<URL_OR_ID>&quality=<QUALITY>",
            "/playlist.m3u8?url=<URL_OR_ID>&quality=<QUALITY>",
            "/player?url=<URL_OR_ID>&quality=<QUALITY>",
        ],
    }


@app.get("/search")
def search_videos(q: str = Query(..., description="検索キーワード"), max_results: int = 10):
    """YouTube動画の検索を行い、結果リストを返却"""
    ydl_opts = {
        'extract_flat': True,
        'quiet': True,
        'no_warnings': True,
    }
    search_query = f"ytsearch{max_results}:{q}"
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            res = ydl.extract_info(search_query, download=False)
            results = []
            for entry in res.get("entries", []):
                results.append({
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "duration": entry.get("duration"),
                    "uploader": entry.get("uploader"),
                    "url": entry.get("url") or f"https://www.youtube.com/watch?v={entry.get('id')}",
                    "thumbnail": f"https://i.ytimg.com/vi/{entry.get('id')}/hqdefault.jpg" if entry.get("id") else None,
                })
            return JSONResponse(content={"query": q, "results": results})
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/info")
def get_info(url: str, quality: str = "best"):
    """指定された画質に基づいて動画情報と直リンクを取得"""
    target_url = normalize_url(url)
    ydl_opts = {
        'format': build_format_string(quality),
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            return JSONResponse(content={
                "title": info.get("title"),
                "duration": info.get("duration"),
                "format_selected": info.get("format"),
                "resolution": f"{info.get('width')}x{info.get('height')}",
                "url": info.get("url"),
                "headers": info.get("http_headers", {}),
                "is_live": info.get("is_live", False),
            })
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/playlist.m3u8")
def get_m3u8(url: str, quality: str = "best"):
    """.m3u8 プレイリスト（画質指定対応）"""
    target_url = normalize_url(url)
    ydl_opts = {
        'format': build_format_string(quality),
        'quiet': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            direct_url = info.get('url')
            headers = info.get('http_headers', {})

        if not direct_url:
            raise HTTPException(status_code=404, detail="Direct URL not found")

        if ".m3u8" in direct_url or info.get("is_live"):
            res = requests.get(direct_url, headers=headers)
            return Response(content=res.text, media_type="application/x-mpegURL")
        else:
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
def get_player(url: str, quality: str = "best"):
    """スタンドアロン軽量プレイヤー"""
    target_url = normalize_url(url)
    ydl_opts = {
        'format': build_format_string(quality),
        'quiet': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            direct_url = info.get('url')
            title = info.get('title', 'Video Player')

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>{title}</title>
    <style>
        body {{ font-family: sans-serif; background: #121212; color: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
        video {{ width: 90%; max-width: 900px; border-radius: 8px; box-shadow: 0 4px 20px rgba(0,0,0,0.5); }}
        h1 {{ font-size: 1.1rem; margin-bottom: 1rem; color: #eee; text-align: center; }}
    </style>
</head>
<body>
    <h1>{title} ({quality})</h1>
    <video controls autoplay src="{direct_url}"></video>
</body>
</html>
"""
        return Response(content=html_content, media_type="text/html")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/ui", response_class=HTMLResponse)
def get_ui():
    """内蔵動画検索・画質選択機能つき統合WebUI"""
    html_content = """<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Stream Proxy & Video Player</title>
    <style>
        * { box-sizing: border-box; }
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #0f0f0f; color: #f1f1f1; margin: 0; padding: 20px; }
        .container { max-width: 1000px; margin: 0 auto; }
        h1 { text-align: center; color: #ff0000; margin-bottom: 20px; }
        .search-box { display: flex; gap: 10px; margin-bottom: 20px; }
        input[type="text"] { flex: 1; padding: 12px; border-radius: 4px; border: 1px solid #333; background: #1f1f1f; color: #fff; font-size: 16px; }
        select, button { padding: 12px 18px; border-radius: 4px; border: none; background: #cc0000; color: #fff; font-size: 16px; cursor: pointer; }
        select { background: #2a2a2a; }
        button:hover { background: #ff0000; }
        .player-section { margin-bottom: 30px; text-align: center; display: none; background: #181818; padding: 15px; border-radius: 8px; }
        video { width: 100%; max-height: 500px; border-radius: 6px; }
        .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 15px; }
        .card { background: #181818; border-radius: 6px; overflow: hidden; cursor: pointer; transition: transform 0.2s; }
        .card:hover { transform: translateY(-4px); background: #222; }
        .card img { width: 100%; aspect-ratio: 16/9; object-fit: cover; }
        .card-body { padding: 10px; }
        .card-title { font-size: 14px; font-weight: bold; line-height: 1.3; height: 36px; overflow: hidden; }
        .card-meta { font-size: 12px; color: #aaa; margin-top: 5px; }
    </style>
</head>
<body>
    <div class="container">
        <h1>YouTube Stream Proxy</h1>
        <div class="search-box">
            <input type="text" id="query" placeholder="検索キーワードまたは動画ID/URLを入力..." onkeydown="if(event.key==='Enter') startSearch()">
            <select id="qualitySelect">
                <option value="best">画質: 自動 (Best)</option>
                <option value="1080p">1080p</option>
                <option value="720p">720p</option>
                <option value="480p">480p</option>
                <option value="360p">360p</option>
                <option value="worst">低画質 (Worst)</option>
            </select>
            <button onclick="startSearch()">検索 / 再生</button>
        </div>

        <div id="playerSection" class="player-section">
            <h2 id="videoTitle" style="font-size: 16px; margin-top: 0;"></h2>
            <video id="videoPlayer" controls autoplay></video>
        </div>

        <div id="results" class="grid"></div>
    </div>

    <script>
        async function playVideo(urlOrId) {
            const quality = document.getElementById('qualitySelect').value;
            const playerSection = document.getElementById('playerSection');
            const videoPlayer = document.getElementById('videoPlayer');
            const videoTitle = document.getElementById('videoTitle');

            videoTitle.innerText = "読み込み中...";
            playerSection.style.display = 'block';

            try {
                const res = await fetch(`/info?url=${encodeURIComponent(urlOrId)}&quality=${quality}`);
                const data = await res.json();
                
                if (data.url) {
                    videoTitle.innerText = `${data.title} (${quality})`;
                    videoPlayer.src = data.url;
                    videoPlayer.play();
                    window.scrollTo({ top: 0, behavior: 'smooth' });
                } else {
                    alert('動画の取得に失敗しました');
                }
            } catch (err) {
                alert('エラーが発生しました: ' + err);
            }
        }

        async function startSearch() {
            const q = document.getElementById('query').value.trim();
            if (!q) return;

            // Direct URL or Video ID input check
            if (q.startsWith('http') || q.length === 11) {
                playVideo(q);
                return;
            }

            const resultsDiv = document.getElementById('results');
            resultsDiv.innerHTML = '<p>検索中...</p>';

            try {
                const res = await fetch(`/search?q=${encodeURIComponent(q)}`);
                const data = await res.json();
                resultsDiv.innerHTML = '';

                data.results.forEach(item => {
                    const card = document.createElement('div');
                    card.className = 'card';
                    card.onclick = () => playVideo(item.id);
                    card.innerHTML = `
                        <img src="${item.thumbnail}" alt="${item.title}">
                        <div class="card-body">
                            <div class="card-title">${item.title}</div>
                            <div class="card-meta">${item.uploader || ''}</div>
                        </div>
                    `;
                    resultsDiv.appendChild(card);
                });
            } catch (err) {
                resultsDiv.innerHTML = '<p>検索エラーが発生しました。</p>';
            }
        }
    </script>
</body>
</html>
"""
    return HTMLResponse(content=html_content)
