# MyFans Downloader

Download videos and images from [myfans.jp](https://myfans.jp) that your account can already access.

| Content | Support |
| --- | :---: |
| Videos 2160p / 1080p / 720p / 480p / 360p | Yes |
| Back-number videos | Yes |
| Images | Yes |
| Quality fallback if a requested resolution is missing | Yes |

## 日本語セットアップガイド（Windows 11 / WSL2 / Docker）

このセクションは、日本語環境で導入から動作確認までを行うための手順です。英語の詳細仕様は後半の各セクションにあります。

### 前提と注意

- 保存できるのは、**自分のアカウントが既に閲覧権限を持っているコンテンツ**だけです。アクセス制限・DRM・ペイウォールの回避は行いません。
- 有料・会員限定の投稿を取得するには `_mfans_token`（myfans.jp ログイン後の Cookie）が必要です。無料・公開の投稿はトークン無しでも取得できます。
- トークンは `header.txt` または環境変数 `AUTH_TOKEN` にだけ保存します。`config.ini` には保存されません（旧版が書き込んだ値は、Settings 画面を保存したときに削除されます）。
- `header.txt` は `.gitignore` 済みで Git には含まれません。初回起動時に空のテンプレートが自動生成されます。手本は `header.txt.example` です。
- 自分が保存する権利を持つコンテンツのみを扱ってください（後述の「ライセンスと利用条件」）。

### Windows 11（ネイティブ）

1. Python 3.9 以降を用意します。未導入なら `SETUP.bat` をダブルクリックすると Python 3.11 と依存パッケージが入ります。
2. ffmpeg を PATH に追加します（動画の保存に必須）。

   ```powershell
   winget install --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
   ffmpeg -version
   ```

   `ffmpeg` が見つからない場合は新しいターミナルを開き直してください。
3. 依存パッケージを入れます。

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. 起動します。`MyfansDownloader.bat` をダブルクリックするか、次を実行します。

   ```powershell
   python main.py
   ```

   メニューで `3` を選ぶと Web UI（http://127.0.0.1:5000）が開きます。`python app.py` でも起動できます。

5. トークンを設定します。Web UI の **Settings** 画面に貼り付けるか、`header.txt` を直接編集します。

```text
authorization: Token token=YOUR_TOKEN_HERE
user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36
```

Web UI は既定で **127.0.0.1 のみ**待ち受けます。同じ LAN の別端末から使う場合だけ `WEB_HOST=0.0.0.0` を明示してください（UI に認証はありません）。

### WSL2（Ubuntu）

1. 必要パッケージを入れます。**`python3-venv` が無いと `python3 -m venv` が `ensurepip is not available` で失敗します。**

   ```bash
   sudo apt update
   sudo apt install -y python3 python3-venv python3-pip ffmpeg
   ```

   `sudo` を使えない環境（`apt` にパスワードが要る等）では、venv を作れません。その場合はユーザー領域に直接入れます。システムの Python パッケージには触れませんが、PEP 668 の警告を承知のうえで実行してください。

   ```bash
   curl -fsSL -o /tmp/get-pip.py https://bootstrap.pypa.io/get-pip.py
   python3 /tmp/get-pip.py --user --break-system-packages
   python3 -m pip install --user --break-system-packages -r requirements.txt
   ```


2. 仮想環境を作って依存関係を入れます。

   ```bash
   python3 -m venv venv
   . venv/bin/activate
   pip install -r requirements.txt
   ```

3. 起動します。Web UI は Windows 側のブラウザから http://localhost:5000 で開けます（WSL2 の localhost 転送）。

   ```bash
   python main.py     # CLI メニュー
   python app.py      # Web UI
   ```

4. `/mnt/c/...` 上はファイル I/O が遅いため、大量にダウンロードする場合は Linux 側（`~/MyfansDownloader` など）へ clone することを推奨します。ダウンロード先は `DOWNLOADS_DIR` で変更できます。

### Docker

```powershell
mkdir config, downloads -Force
docker compose up -d --build
```

- 事前に `config/header.txt` へトークンを書くか、`AUTH_TOKEN` を環境変数で渡します（未設定なら空のテンプレートが作られます）。
- コンテナ内では 0.0.0.0 で待ち受けます。ホスト側は `-p 127.0.0.1:5000:5000` のように **ループバック限定**で公開してください。
- Linux では compose が UID 1000 で動くため、`sudo chown -R 1000:1000 config downloads` が必要です。

単体で動かす場合:

```powershell
docker build -t myfans-downloader:local .
docker run -d --name myfans-downloader `
  -p 127.0.0.1:5000:5000 `
  -v "${PWD}\config:/config" `
  -v "${PWD}\downloads:/downloads" `
  myfans-downloader:local
curl http://127.0.0.1:5000/api/settings
```

### 動作確認（自作コンテンツのみ）

外部サービスへアクセスせず、自分で生成した HLS で保存処理を検証できます。

```powershell
python -m unittest discover -s tests -v
```

`tests/test_local_hls.py` は ffmpeg で 6 秒のテスト動画を生成し、ローカル HTTP サーバから HLS として配信して、次を確認します。

- セグメント並列ダウンロード + ffmpeg remux で再生可能な MP4 になる
- 既に正常なファイルがある場合は再ダウンロードしない（重複スキップ）
- 破損したファイルは検出してダウンロードし直す
- ストリームを持たない偽装ファイルを「正常」と誤判定しない
- コンテナは正常でも中身（先頭のビットストリーム）が壊れたファイルを「正常」と誤判定しない

### 保存先・ファイル名・重複・エラー表示

| 項目 | 動作 |
| --- | --- |
| 保存先 | `downloads/<クリエイター名>/videos` と `.../images`（`config.ini` の `output_dir` / `DOWNLOADS_DIR` で変更） |
| ファイル名 | 既定 `{creator}_{date}_{id}`。`{title}` も使用可。Windows の禁止文字 `<>:"/\|?*` は `_` に置換、予約名（`CON` など）は `_` を前置、長すぎる名前は切り詰め。**文字数（100 文字）に加えて UTF-8 で 255 バイト以内に収めます**（ext4 / APFS のファイル名上限。日本語は 1 文字 3 バイトなので、Linux では 100 文字のままだと `File name too long` になります） |
| 重複 | `download_state.json` の完了記録と既存ファイルの検証でスキップ。検証は ffprobe のストリーム確認に加えて、先頭 12 秒と末尾 6 秒のデコードを行い、エラーが出るファイルは削除して再取得（中間部分の破損は対象外） |
| エラー表示 | Web UI の進捗ログと `myfans_downloader.log`。失敗した投稿は `failed_files` に記録し、最後に必ず `DONE` を通知 |

### 認証情報の取り扱い

- トークンは `header.txt` と `AUTH_TOKEN` にのみ保存する。`config.ini` には書かない。
- `GET /api/settings` はトークン本体を返さない（`auth_token_set` の真偽のみ）。
- ログと `download_state.json` にトークンを含めない。
- Git に含まれるのは `header.txt.example` だけ。`header.txt` は ignore 済みなので、誤ってコミットしない。
- 共有 PC では `header.txt` のファイル権限に注意する。

## Requirements

- Python 3.9 or newer
- [FFmpeg](https://ffmpeg.org/) on your `PATH` (needed for videos)
- A MyFans account token for paid or members-only posts (optional for free/public posts)

On Windows you can run `SETUP.bat` once to install Python and dependencies, then `MyfansDownloader.bat` to start.

## Set your token

Paid and members-only posts need the `_mfans_token` cookie from myfans.jp after you sign in.

1. Open [myfans.jp](https://myfans.jp) and log in.
2. In browser DevTools, copy `_mfans_token`.
3. Put it in `header.txt` in the project folder (CLI) or in `config/header.txt` (Docker):

```
authorization: Token token=YOUR_TOKEN_HERE
user-agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36
```

`header.txt` is git-ignored and created automatically on first run; `header.txt.example` shows the expected format. You can paste either the raw cookie value or a full `Token token=...` line. The token is never written to `config.ini`, and the Settings page drops any token saved there by older versions. Do not commit or share this file.

![Find the token in cookies](https://github.com/FudgeRK/MyfansVideoDownload/assets/30218389/d1beaf05-bdd7-4ee9-8799-fa7590fce79a)
![Authorization header format](https://github.com/FudgeRK/MyfansVideoDownload/assets/30218389/04357ec0-b076-4372-8dd1-31f2b9602901)

## Tutorial

[![Tutorial video](https://i.vimeocdn.com/video/1906551049-edd0aa942beaa0f83af9e3c04e3aba98d51253b81bf837967309ec1fb7cac618-d?mw=900&q=85)](https://vimeo.com/990745787)

## Python usage

From the project folder:

```bash
pip install -r requirements.txt
python main.py
```

`MyfansDownloader_unified.py` is the same menu with an extra CLI / web choice.

| Option | What it does |
| --- | --- |
| Download videos | All posts for a creator, a single post ID, or a list of IDs. Quality is selectable. |
| Download images | All image posts for a creator. |
| Web interface | Browser UI at http://127.0.0.1:5000 |

Downloads go to `downloads/<creator>/videos` or `downloads/<creator>/images` by default. Filenames and the output folder are set in `config.ini`.

## Docker usage

### Docker Compose

```bash
mkdir -p config downloads
# put header.txt in ./config
# Linux: the compose file runs as UID 1000, so grant write access:
#   sudo chown 1000:1000 config downloads
docker compose up
```

Keep port 5000 on localhost. Files are written to `./downloads`.

### Docker run

```bash
docker run -it \
  -e FILENAME_PATTERN="{creator}_{date}_{id}" \
  -e FILENAME_SEPARATOR="_" \
  -e THREAD_COUNT="3" \
  -v "$(pwd)/config:/config" \
  -v "$(pwd)/downloads:/downloads" \
  -p 5000:5000 \
  frequency2098/myfans-downloader:latest
```

## Configuration

| Setting | Where | Default |
| --- | --- | --- |
| Output folder | `config.ini` `[Settings] output_dir` or `DOWNLOADS_DIR` | `downloads` |
| Filename pattern | `config.ini` `[Filename] pattern` or `FILENAME_PATTERN` | `{creator}_{date}_{id}` |
| Filename separator | `config.ini` `[Filename] separator` or `FILENAME_SEPARATOR` | `_` |
| Post download threads | `config.ini` `[Threads] threads` or `THREAD_COUNT` | `3` |
| HLS segment threads | `SEGMENT_DOWNLOAD_THREADS` | `8` |
| JSON metadata | `WRITE_METADATA` (`1` / `0`) | `0` |
| Auth token | `header.txt` or `AUTH_TOKEN` | empty |
| Web bind address | `WEB_HOST` | `127.0.0.1` (`0.0.0.0` in Docker) |
| Web port | `WEB_PORT` | `5000` |

Filename placeholders: `{creator}`, `{date}`, `{id}`, `{title}`.

The web **Settings** page updates the token, filename pattern, and thread count without wiping the rest of `config.ini`.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Contributing

Bug reports and pull requests are welcome: [open a PR](https://github.com/tonbiattack/MyfansDownloader/pulls) or [file an issue](https://github.com/tonbiattack/MyfansDownloader/issues).

## ライセンスと利用条件

- 本リポジトリは **GNU General Public License v3.0**（[`LICENSE`](LICENSE)）で公開されています。再配布・改変の条件は `LICENSE` に従います。
- myfans.jp の[利用規約](https://myfans.jp/terms)を確認し、**自分が保存する権利を持つコンテンツのみ**を扱ってください。第三者のコンテンツの再配布・共有は規約違反や著作権侵害になり得ます。
- 本ツールは非公式であり、myfans.jp および運営会社とは関係ありません。利用は自己責任で行ってください。
- アクセス制限・DRM・ペイウォールの回避を目的とした利用は想定していません。

## Special thanks

[Shenggang](https://github.com/Shenggang), [bluems](https://github.com/bluems), [Serph91P](https://github.com/Serph91P), [albertphil](https://github.com/albertphil), [0xSho](https://github.com/mydcxiao), [Foxtopus](https://github.com/Foxtopus)
