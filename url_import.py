from ipaddress import ip_address
from pathlib import Path
import re
from socket import getaddrinfo, SOCK_STREAM
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import BaseHandler

from yt_dlp import YoutubeDL
from yt_dlp.networking._urllib import UrllibRH


def validate_youtube_destination(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.port not in (None, 443) or not (
                host in {"youtubei.googleapis.com", "youtube.googleapis.com"}
                or any(host == domain or host.endswith("." + domain)
                       for domain in ("youtube.com", "googlevideo.com", "ytimg.com"))
            )):
        raise ValueError("Unsupported YouTube network destination")
    addresses = getaddrinfo(host, 443, type=SOCK_STREAM)
    if not addresses or any(not ip_address(address[4][0]).is_global or ip_address(address[4][0]).is_multicast
                            for address in addresses):
        raise ValueError("YouTube network destination is not public")


class PublicYouTubeRequests(BaseHandler):
    handler_order = 100

    def https_request(self, request):
        try:
            validate_youtube_destination(request.full_url)
        except (ValueError, OSError) as exc:
            raise URLError("Blocked YouTube network destination") from exc
        return request

    http_request = https_request
    ftp_request = https_request
    data_request = https_request
    file_request = https_request


class YouTubeTransportRH(UrllibRH):
    _SUPPORTED_URL_SCHEMES = ("https",)

    def _create_instance(self, proxies, cookiejar, legacy_ssl_support=None):
        opener = super()._create_instance({}, cookiejar, legacy_ssl_support)
        opener.add_handler(PublicYouTubeRequests())
        return opener


class YouTubeDownloader(YoutubeDL):
    def build_request_director(self, handlers, preferences=None):
        return super().build_request_director([YouTubeTransportRH])


def youtube_url(value):
    value = value.strip()
    if len(value) > 2048 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Invalid YouTube link")
    p = urlsplit(value)
    if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443):
        raise ValueError('Use an HTTPS YouTube video link')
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
    url = youtube_url(url)
    def hook(d):
        size = d.get('downloaded_bytes', 0) or 0
        other = sum(p.stat().st_size for p in Path(directory).glob('source.*') if p.is_file() and str(p) not in (d.get('filename'), d.get('tmpfilename')))
        if size + other > limit: raise ValueError('Video exceeds 2 GB')
        if size > limit: raise ValueError('Video exceeds 2 GB')
        total = d.get('total_bytes') or d.get('total_bytes_estimate')
        progress(min(8, int(8 * size / total)) if total else 1)
    opts = dict(format='bestvideo[ext=mp4][protocol=https][height<=2160]+bestaudio[ext=m4a][protocol=https]/best[ext=mp4][protocol=https][height<=2160]', outtmpl=str(Path(directory)/'source.%(ext)s'), merge_output_format="mp4", noplaylist=True, max_filesize=limit, socket_timeout=20, retries=2, progress_hooks=[hook], quiet=True, no_warnings=True, cachedir=False, restrictfilenames=True)
    opts['js_runtimes'] = {'node': {}}
    opts.update(allowed_extractors=["youtube"], proxy="", enable_file_urls=False)
    with YouTubeDownloader(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = Path(directory)/'source.mp4'
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError('No compatible MP4 under 2 GB was downloaded')
    return path, str(info.get('title') or 'YouTube video')[:200]

