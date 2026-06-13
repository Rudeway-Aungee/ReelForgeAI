# Windows Setup Guide

## 1. Open PowerShell

Open PowerShell inside the project folder.

## 2. Create virtual environment

```powershell
py -m venv .venv
```

## 3. Activate it

```powershell
.venv\Scripts\activate
```

If PowerShell blocks activation, run:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then activate again:

```powershell
.venv\Scripts\activate
```

## 4. Install packages

```powershell
pip install -r requirements.txt
```

## 5. Install FFmpeg

```powershell
winget install Gyan.FFmpeg
```

Close PowerShell and open it again.

Check:

```powershell
ffmpeg -version
```

## 6. Run the project

Put a video inside `input/`, then run:

```powershell
python run_cli.py --video input/my_video.mp4
```

## 7. Run the dashboard

```powershell
streamlit run streamlit_app.py
```
