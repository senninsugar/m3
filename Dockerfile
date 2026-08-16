# ベースイメージに軽量なPython 3.11を使用
FROM python:3.11-slim

# 作業ディレクトリの設定
WORKDIR /app

# 依存ライブラリのインストール
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ソースコードのコピー
COPY . .

# 環境変数PORT（Render側から指定される）を読み込んで起動
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}
