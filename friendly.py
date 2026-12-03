"""Plain-language errors (viewer feedback, 24 Nov: "failed link fetching", "full storage", "missing FFmpeg").

yt-dlp, FFmpeg and Python raise long technical messages. This turns the common ones into one short sentence that says what happened
and the first thing to try, in simple English. Anything it does not know is passed through unchanged (the
Report a problem button still sends the original text).
"""
import re

RULES = [
    (r'no space left|errno 28|not enough space|disk full|there is not enough space',
     'Your disk is full. Open Storage in the left sidebar and press the clean-up buttons, or delete old clips.'),
    (r'private video|this video is private',
     'This video is private, so nobody can download it. Ask the owner to make it public or unlisted, or upload the MP4 file.'),
    (r'members[- ]only|join this channel|available to this channel.s members',
     'This video is for channel members only. Upload the MP4 file instead.'),
    (r'confirm your age|age[- ]restricted|inappropriate for some users',
     'This video is age-restricted. Settings is not enough: sign in to YouTube in your browser, choose that browser under "YouTube blocked the download?" in Advanced, then try again, or upload the MP4.'),
    (r'not available in your country|blocked it in your country|geo.?restrict',
     'This video is blocked in your country. Upload the MP4 file instead.'),
    (r'video unavailable|video is unavailable|this video is not available|has been removed|no longer available|does not exist|http error 404',
     'This video is not available any more (removed, deleted or wrong link). Check the link by opening it in your browser.'),
    (r'unsupported url|no video formats found|is not a valid url|unable to extract',
     'This link is not a video Pegao can read. Paste the link of one video (YouTube, Twitch or Kick), not a channel, search or playlist page.'),
    (r'getaddrinfo|name resolution|network is unreachable|connection (?:reset|refused|aborted)|timed out|timeout|remote end closed|ssl|connection error|failed to connect',
     'No internet, or a very slow connection, so the video could not be fetched. Check your internet and press Make clips again. On mobile data or a VPN YouTube may also block downloads: try Wi-Fi.'),
    (r'ffmpeg.{0,40}not found|ffprobe.{0,40}not found|no such file or directory.{0,30}ff(?:mpeg|probe)|winerror 2.{0,80}ff(?:mpeg|probe)',
     'FFmpeg (the video cutter) is missing on this PC. Click the red FFmpeg chip at the top of the page to install it, or run the setup script again.'),
    (r'live (?:event|stream) will begin|premieres in|this live event|is_upcoming',
     'This is a live stream that has not ended. Use Live clipping for it, or wait until it finishes and use Make clips on the finished video.'),
    (r'copyright|blocked it on copyright grounds',
     'YouTube blocks downloading this video (a rights holder restriction). Upload the MP4 file you own instead.'),
]
_COMPILED = [(re.compile(p, re.I), en) for p, en in RULES]


def explain(error):
    """(plain text, original text) for an error or message. Unknown errors keep their own text; the bot-check message from ytdl.py is already plain."""
    original = str(error or '').strip()
    low = original.lower()
    if 'youtube blocked this download' in low:      # ytdl.GUIDE: already readable and specific
        return original, original
    for rx, en in _COMPILED:
        if rx.search(original):
            return en, original
    return original, original
