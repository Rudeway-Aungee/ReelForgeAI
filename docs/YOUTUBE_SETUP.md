# ReelForge AI YouTube Source + Upload Setup

## What this feature does

ReelForge AI can now:

1. Save a YouTube link as source metadata for a video you own, have licensed, or have permission to edit/reupload.
2. Create reels from the authorized local source file.
3. Upload exported reels/Shorts to your connected YouTube channel using the official YouTube Data API.

## Important copyright/permission rule

This feature is not a YouTube downloader and does not bypass YouTube restrictions. Do not use it to download or repost third-party streamer videos unless you have permission or a license that allows your intended use.

## YouTube source workflow

1. Get the authorized source video file.
2. Put it in the `input/` folder.
3. Open the dashboard:

```bash
streamlit run streamlit_app.py
```

4. Go to the `YouTube` tab.
5. Paste the YouTube link.
6. Confirm rights/permission.
7. Select the local source file from `input/`.
8. Save the source record or create reels from it.

CLI example:

```bash
python run_cli.py --youtube-link "https://www.youtube.com/watch?v=VIDEO_ID" --confirm-rights --video "input/authorized_source.mp4" --preset youtube_shorts
```

## Upload to YouTube channel

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Google Cloud setup

1. Open Google Cloud Console.
2. Create or select a project.
3. Enable `YouTube Data API v3`.
4. Configure OAuth consent screen.
5. Create OAuth client credentials.
6. Choose `Desktop app`.
7. Download the JSON file.
8. Rename it to:

```text
client_secrets.json
```

9. Put it in the ReelForge project folder beside `run_cli.py`.

### 3. Upload from dashboard

Run:

```bash
streamlit run streamlit_app.py
```

Open the `YouTube` tab, select reels, choose privacy, then click upload.

### 4. Upload from CLI

```bash
python run_cli.py --video "input/my_video.mp4" --preset youtube_shorts --upload-youtube --youtube-title "My Short" --youtube-description "Created with ReelForge AI" --youtube-tags "shorts,reels" --youtube-privacy private
```

Default upload privacy is `private`. Review the video in YouTube Studio before making it public.
