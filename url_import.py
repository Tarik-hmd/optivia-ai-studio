from pathlib import Path
from urllib.parse import urlsplit
import re


def youtube_url(value):
    p = urlsplit(value.strip())
    if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443):
        raise ValueError('Use an HTTPS YouTube video link')
    from urllib.parse import parse_qs
    if p.hostname == 'youtu.be':
        video = p.path.strip('/')
    elif p.hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        video = parse_qs(p.query).get('v', [''])[0] if p.path == '/watch' else p.path.removeprefix('/shorts/') if p.path.startswith('/shorts/') else ''
    else:
        video = ''
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video):
        raise ValueError('Only individual YouTube video links are supported')
    return 'https://www.youtube.com/watch?v=' + video


def download_video(url, directory, progress, limit):
    from yt_dlp import YoutubeDL
    def hook(d):
        size = d.get('downloaded_bytes', 0) or 0
        other = sum(p.stat().st_size for p in Path(directory).glob('source.*') if p.is_file() and str(p) not in (d.get('filename'), d.get('tmpfilename')))
        if size + other > limit: raise ValueError('Video exceeds 2 GB')
        if size > limit: raise ValueError('Video exceeds 2 GB')
        total = d.get('total_bytes') or d.get('total_bytes_estimate')
        progress(min(8, int(8 * size / total)) if total else 1)
    opts = dict(format='bestvideo[ext=mp4][height<=2160]+bestaudio[ext=m4a]/best[ext=mp4][height<=2160]', outtmpl=str(Path(directory)/'source.%(ext)s'), merge_output_format="mp4", noplaylist=True, max_filesize=limit, socket_timeout=20, retries=2, progress_hooks=[hook], quiet=True, no_warnings=True, cachedir=False, restrictfilenames=True)
    opts['js_runtimes'] = {'node': {}}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = Path(directory)/'source.mp4'
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError('No compatible MP4 under 2 GB was downloaded')
    return path, str(info.get('title') or 'YouTube video')[:200]

