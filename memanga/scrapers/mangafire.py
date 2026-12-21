"""
MangaFire.to scraper using the site's JSON API.

MangaFire moved from server-rendered /manga/slug.hid pages with /ajax
endpoints to an SPA under /title/hid-slug backed by a JSON API:

- GET /api/v2/titles?keyword={query}                              (search)
- GET /api/v2/titles/{hid}/chapters?language=en&limit=100&page=N  (chapter list)
- GET /api/v2/chapters/{chapter_id}                               (page image URLs)

Every call carries a time-based ``vrf`` query parameter computed by
``sign_api_request`` below; a tokenless call is answered with HTTP 403
``{"message": "Missing token."}``. Successful answers are encrypted and
compressed (``decode_api_body``). Both use keys the site replaces with
every rebuild of its script, about once a day, so they are read from that
script in a headless browser (``read_site_keys``) once per run and again
when the site retires them. Everything else runs on plain HTTP.

Image descrambling based on:
- https://github.com/f4rh4d-4hmed/MangaFire-API

Request signing, answer decoding and reading the keys based on:
- keiyoushi extensions-source, all/mangafire VrfSigner.kt
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import threading
import time
import zlib
from io import BytesIO
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse

from ..first_run import BrowserSetupError, browser_launch_error
from ..image_limits import ImageTooLargeError, open_image
from .base import (
    BaseScraper, Chapter, Manga, BROWSER_USER_AGENT, BROWSER_USER_AGENT_SHORT,
    _identifies_as_image,
)
from .playwright_base import BrowserWorker, step_timeout_ms

import requests

logger = logging.getLogger(__name__)


BASE_URL = "https://mangafire.to"

# Every API route lives under this prefix. The signature covers the full
# path as sent, prefix included: /api/v2/titles/dkw/chapters?... is signed
# as exactly that text.
API_PREFIX = "/api/v2"


class MangaFireError(RuntimeError):
    """Raised when MangaFire returns an error instead of scraper data."""


class MangaFireTokenError(MangaFireError):
    """MangaFire refused the request's ``vrf`` token (invalid, missing,
    expired or signed with a retired key), or the keys to sign with could
    not be read."""


class MangaFireChallengeError(MangaFireError):
    """MangaFire answered with a captcha or Cloudflare challenge, not data."""


# ==================== Image Descrambler ====================
class ImageDescrambler:
    """
    Descramble MangaFire images.

    MangaFire scrambles images by dividing them into pieces and rearranging them.
    The offset parameter determines how pieces are shifted.

    Based on the Tachiyomi extension (keiyoushi extensions-source,
    all/mangafire ImageInterceptor.kt) and MangaFire-API implementation.
    Pieces are moved, never altered: the result keeps the source's mode,
    palette and transparency and is saved in the source's format.
    """
    PIECE_SIZE = 200
    MIN_SPLIT_COUNT = 5

    @staticmethod
    def ceil_div(a: int, b: int) -> int:
        """Ceiling division."""
        return (a + (b - 1)) // b

    @classmethod
    def descramble(cls, image_data: bytes, offset: int) -> bytes:
        """
        Descramble an image with the given offset.

        Args:
            image_data: Raw image bytes (scrambled)
            offset: Scramble offset from page data

        Returns:
            Descrambled image bytes
        """
        if offset <= 0:
            # Not scrambled, return as-is
            return image_data

        img = open_image(BytesIO(image_data))
        width, height = img.size

        # Start from a copy so mode, palette and info carry over; the
        # piece grid below covers every pixel, so each one is rewritten.
        result = img.copy()

        # Calculate piece dimensions
        piece_width = min(cls.PIECE_SIZE, cls.ceil_div(width, cls.MIN_SPLIT_COUNT))
        piece_height = min(cls.PIECE_SIZE, cls.ceil_div(height, cls.MIN_SPLIT_COUNT))

        # Calculate grid size
        x_max = cls.ceil_div(width, piece_width) - 1
        y_max = cls.ceil_div(height, piece_height) - 1

        # Reassemble pieces
        for y in range(y_max + 1):
            for x in range(x_max + 1):
                # Destination position
                x_dst = piece_width * x
                y_dst = piece_height * y

                # Piece size (may be smaller at edges)
                w = min(piece_width, width - x_dst)
                h = min(piece_height, height - y_dst)

                # Source position (apply offset for non-edge pieces)
                if x == x_max:
                    x_src = piece_width * x
                else:
                    x_src = piece_width * ((x_max - x + offset) % x_max)

                if y == y_max:
                    y_src = piece_height * y
                else:
                    y_src = piece_height * ((y_max - y + offset) % y_max)

                # Crop from source and paste to destination
                piece = img.crop((x_src, y_src, x_src + w, y_src + h))
                result.paste(piece, (x_dst, y_dst))

        # Save to bytes
        output = BytesIO()
        # Preserve format, default to JPEG
        fmt = img.format or 'JPEG'
        if fmt.upper() == 'JPEG':
            result.save(output, format='JPEG', quality=95)
        else:
            extra = {}
            if 'transparency' in img.info:
                # Palette / colour-key transparency is not kept by save()
                # unless passed back explicitly.
                extra['transparency'] = img.info['transparency']
            result.save(output, format=fmt, **extra)

        return output.getvalue()


# ==================== Request signing ====================
# MangaFire's API checks a ``vrf`` query parameter: an HMAC-SHA256 over the
# current 10-minute period and the request's path and query exactly as
# sent, so a token is single-purpose and short-lived. The server accepts
# the current period and its two neighbours, and refuses anything else
# with HTTP 403 {"code": "invalid_token" | "missing_token" |
# "token_expired"}. The keys are the site's own public client values, the
# same for every visitor; once replaced, the old ones are refused with
# {"code": "key_retired"}. The scheme carries no session state, so signing
# itself needs neither a browser nor cookies.
class SiteKeys(NamedTuple):
    """The values one build of MangaFire's script signs and decodes with."""

    prefix: str
    """First part of every token."""
    sign: bytes
    """HMAC-SHA256 key of the tokens."""
    data: bytes
    """AES-256 key of the encrypted answers."""


_TOKEN_WINDOW_S = 600

_BASE36_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _base36(number: int) -> str:
    """``number`` in base 36 with lower-case letters (``1797600000 // 600``
    is ``1s7q8``)."""
    digits = ""
    while True:
        number, rest = divmod(number, 36)
        digits = _BASE36_DIGITS[rest] + digits
        if not number:
            return digits


def sign_api_request(target: str, keys: SiteKeys,
                     now: Optional[float] = None) -> str:
    """Return the ``vrf`` token for one API call, signed with ``keys``.

    ``target`` is the path with its query exactly as it will be sent,
    without ``vrf`` (``/api/v2/titles?keyword=one+piece``). ``now`` is the
    Unix time to sign for; it defaults to the current time.
    """
    seconds = time.time() if now is None else now
    period = _base36(int(seconds // _TOKEN_WINDOW_S))
    mac = hmac.new(keys.sign, f"{period}\n{target}".encode("utf-8"),
                   hashlib.sha256).digest()
    return (f"{keys.prefix}.{period}."
            f"{base64.urlsafe_b64encode(mac).decode('ascii')[:16]}")


# ==================== Reading the site's keys ====================
# The keys sit in an obfuscated script that is generated anew with every
# build, so its text is no stable place to parse them from. What stays is
# how the script uses them: it hands both to ``crypto.subtle.importKey``
# when it loads, and exports the function that signs a request. The page
# below records the first and calls the second.
_KEY_SCRIPT_RE = re.compile(
    r"""https://[^"'\s<>\\]+/polyfill-[^"'\s<>\\/]+\.js""")
# Signed to learn the token prefix and to check the scheme; never sent.
_SAMPLE_TARGET = f"{API_PREFIX}/me"
_KEYS_PAGE = """<!doctype html>
<script type="module">
const keys = {};
const importKey = SubtleCrypto.prototype.importKey;
SubtleCrypto.prototype.importKey = function (format, key, algorithm) {
    keys[algorithm.name ?? algorithm] = Array.from(
        new Uint8Array(key), byte => byte.toString(16).padStart(2, '0')).join('');
    return importKey.apply(this, arguments);
};
try {
    const site = await import(SCRIPT_URL);
    let token = null;
    for (const sign of Object.values(site)) {
        // The signer takes the request and a function giving its URL.
        if (typeof sign !== 'function' || sign.length !== 2) continue;
        try {
            const signed = await sign(
                {method: 'get', url: location.origin + SAMPLE_TARGET},
                request => request.url);
            token = new URL(signed.url).searchParams.get('vrf');
        } catch {
            continue;
        }
        if (token) break;
    }
    window.siteKeys = {token, sign: keys['HMAC'], data: keys['AES-GCM']};
} catch (error) {
    window.siteKeys = {error: String(error)};
}
</script>
"""
# Budget for one read, browser start included.
_KEY_READ_TIMEOUT_S = 90.0
# The browser is started for one read and closed again, so there is
# nothing to clean up when the program exits.
_key_worker = BrowserWorker(thread_name_prefix="mangafire-keys")


def _run_key_script(script_url: str) -> dict:
    """Load the site's key script in a browser and return what it used:
    ``token`` (for ``_SAMPLE_TARGET``), ``sign`` and ``data`` (hex), or
    ``error``. Runs on ``_key_worker``.

    The script gets an empty page at the site's address. Only files next
    to it are loaded; anything else it asks for is blocked.
    """
    from playwright.sync_api import sync_playwright

    page_url = f"{BASE_URL}/"
    script_dir = script_url.rsplit('/', 1)[0] + '/'
    body = (_KEYS_PAGE.replace('SCRIPT_URL', json.dumps(script_url))
            .replace('SAMPLE_TARGET', json.dumps(_SAMPLE_TARGET)))

    def serve(route):
        url = route.request.url
        if url == page_url:
            route.fulfill(content_type='text/html; charset=utf-8', body=body)
        elif url.startswith(script_dir):
            route.continue_()
        else:
            route.abort()

    with sync_playwright() as pw:
        try:
            browser = pw.firefox.launch(headless=True,
                                        timeout=step_timeout_ms(60000))
        except Exception as e:
            # A missing browser build says how to fix it (#217).
            setup_error = browser_launch_error(e)
            if setup_error is not None:
                raise setup_error from e
            raise
        try:
            page = browser.new_page()
            page.route('**/*', serve)
            page.goto(page_url, wait_until='commit',
                      timeout=step_timeout_ms(30000))
            return page.wait_for_function(
                '() => window.siteKeys', timeout=step_timeout_ms(60000),
            ).json_value()
        finally:
            browser.close()


def _check_site_keys(found: dict) -> SiteKeys:
    """Turn ``_run_key_script``'s result into ``SiteKeys``.

    Raises ``ValueError`` unless both keys are complete and
    ``sign_api_request`` gives the very token the site's script made, so
    a changed signing scheme is noticed here and not as a refused request.
    """
    if found.get('error'):
        raise ValueError(f"the site's script failed: {found['error']}")
    token = found.get('token') or ''
    match = re.fullmatch(r'([\w-]+)\.([0-9a-z]+)\.[\w-]+', token, re.ASCII)
    if match is None:
        raise ValueError(f"the site's script made no usable token ({token!r})")
    keys = SiteKeys(match.group(1), bytes.fromhex(found.get('sign') or ''),
                    bytes.fromhex(found.get('data') or ''))
    if len(keys.sign) != 32 or len(keys.data) != 32:
        raise ValueError("the site's script did not use two 32-byte keys")
    period_start = int(match.group(2), 36) * _TOKEN_WINDOW_S
    if sign_api_request(_SAMPLE_TARGET, keys, now=period_start) != token:
        raise ValueError("the site's signing scheme has changed")
    return keys


def read_site_keys(script_url: str) -> SiteKeys:
    """Read the keys the site's script at ``script_url`` works with.

    Raises ``BrowserSetupError`` when the browser is not installed and
    ``MangaFireTokenError`` for any other failure. A failure of the
    browser is kept as the error's cause; keys that turn out unusable are
    a change on the site, so that error has none.
    """
    message = (f"Could not read MangaFire's current signing keys from "
               f"{script_url}")
    try:
        found = _key_worker.call(
            "mangafire", _KEY_READ_TIMEOUT_S, _run_key_script, script_url)
    except BrowserSetupError:
        raise
    except Exception as e:
        # Playwright appends a multi-line call log to its messages.
        detail = (str(e).strip() or type(e).__name__).splitlines()[0]
        raise MangaFireTokenError(f"{message}: {detail}") from e
    try:
        return _check_site_keys(found)
    except ValueError as e:
        raise MangaFireTokenError(f"{message}: {e}") from None


class SiteKeyCache:
    """The keys in use, shared by every scraper of the process.

    Callers that need new keys at the same time wait for one read
    instead of each starting a browser.
    """

    def __init__(self, keys: Optional[SiteKeys] = None):
        self._keys = keys
        self._lock = threading.Lock()

    def get(self, read: Callable[[], SiteKeys],
            retired: Optional[SiteKeys] = None) -> SiteKeys:
        """The current keys; calls ``read`` for them when there are none
        yet or when they are still the ``retired`` ones."""
        with self._lock:
            if self._keys is None or self._keys == retired:
                self._keys = read()
            return self._keys


_site_keys = SiteKeyCache()


# ==================== Answer decoding ====================
# A successful answer carries ``x-enc: 1``: 12 bytes of nonce, then
# AES-256-GCM ciphertext with its 16-byte tag at the end, over a raw
# deflate stream of the JSON text. Error answers are plain JSON.
#
# Only the counter-mode half of GCM is done here, with a small AES-256
# (encryption direction only, FIPS 197). The tag is not checked, on
# purpose: the key is a public value every client has, so the tag cannot
# prove where the data came from; the transport is already protected by
# TLS; and a wrong key or a damaged body fails at inflate or at JSON
# parsing. This cipher is not constant-time. Nothing here is secret, so
# that does not matter, but do not reuse it for real secrets.
_GCM_NONCE_SIZE = 12
_GCM_TAG_SIZE = 16
# Largest decoded answer accepted. A full chapter list page is far below.
_MAX_DECODED_BYTES = 16 * 1024 * 1024


def _xtime(value: int) -> int:
    """Multiply by x (that is, 2) in AES's field GF(2^8)."""
    value <<= 1
    return (value ^ 0x11B) if value & 0x100 else value


def _gf_mul(a: int, b: int) -> int:
    """Multiply two elements of GF(2^8)."""
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = _xtime(a)
        b >>= 1
    return result


def _build_sbox() -> bytes:
    """AES S-box from its definition: the multiplicative inverse in
    GF(2^8) (0 for 0), then the affine map with constant 0x63."""
    sbox = bytearray(256)
    for value in range(256):
        inverse = 0
        if value:
            # a^254 is a^-1 in GF(2^8).
            inverse, base, power = 1, value, 254
            while power:
                if power & 1:
                    inverse = _gf_mul(inverse, base)
                base = _gf_mul(base, base)
                power >>= 1
        out = inverse
        for shift in range(1, 5):
            out ^= ((inverse << shift) | (inverse >> (8 - shift))) & 0xFF
        sbox[value] = out ^ 0x63
    return bytes(sbox)


_SBOX = _build_sbox()


def _aes256_round_keys(key: bytes) -> List[bytes]:
    """The 15 round keys of AES-256 (FIPS 197, 5.2)."""
    if len(key) != 32:
        raise ValueError("AES-256 needs a 32-byte key")
    words = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    rcon = 1
    for i in range(8, 60):
        word = list(words[i - 1])
        if i % 8 == 0:
            word = [_SBOX[b] for b in word[1:] + word[:1]]
            word[0] ^= rcon
            rcon = _xtime(rcon)
        elif i % 8 == 4:
            word = [_SBOX[b] for b in word]
        words.append([a ^ b for a, b in zip(words[i - 8], word)])
    return [bytes(sum(words[4 * r:4 * r + 4], [])) for r in range(15)]


def _aes256_encrypt_block(round_keys: List[bytes], block: bytes) -> bytes:
    """Encrypt one 16-byte block (FIPS 197, 5.1). The state is kept in
    input order: byte ``row + 4 * column``."""
    state = [b ^ k for b, k in zip(block, round_keys[0])]
    for rnd in range(1, 15):
        state = [_SBOX[b] for b in state]
        # ShiftRows: row r moves r columns to the left.
        state = [state[(i + 4 * (i % 4)) % 16] for i in range(16)]
        if rnd != 14:
            mixed = []
            for c in range(0, 16, 4):
                a0, a1, a2, a3 = state[c:c + 4]
                total = a0 ^ a1 ^ a2 ^ a3
                mixed += [a0 ^ total ^ _xtime(a0 ^ a1),
                          a1 ^ total ^ _xtime(a1 ^ a2),
                          a2 ^ total ^ _xtime(a2 ^ a3),
                          a3 ^ total ^ _xtime(a3 ^ a0)]
            state = mixed
        state = [b ^ k for b, k in zip(state, round_keys[rnd])]
    return bytes(state)


def _inflate_raw(data: bytes) -> bytes:
    """Inflate a raw deflate stream (no zlib header), at most
    ``_MAX_DECODED_BYTES`` of output; anything else is a ``ValueError``."""
    inflater = zlib.decompressobj(-15)
    try:
        out = inflater.decompress(data, _MAX_DECODED_BYTES)
    except zlib.error as e:
        raise ValueError(f"not a deflate stream: {e}") from e
    if inflater.unconsumed_tail:
        raise ValueError(
            f"decoded answer is larger than {_MAX_DECODED_BYTES} bytes")
    if not inflater.eof:
        raise ValueError("deflate stream is incomplete")
    if inflater.unused_data:
        raise ValueError("data left over after the deflate stream")
    return out


def decode_api_body(body: bytes, key: bytes):
    """Decode an encrypted API answer to its JSON value.

    ``key`` is ``SiteKeys.data``. Raises ``ValueError`` when the body
    cannot be decoded; undecoded bytes are never returned.
    """
    if not isinstance(body, (bytes, bytearray)) \
            or len(body) < _GCM_NONCE_SIZE + _GCM_TAG_SIZE:
        raise ValueError("encrypted answer is too short")
    nonce = bytes(body[:_GCM_NONCE_SIZE])
    ciphertext = bytes(body[_GCM_NONCE_SIZE:-_GCM_TAG_SIZE])
    round_keys = _aes256_round_keys(key)
    plain = bytearray()
    # GCM with a 96-bit nonce: the counter block of ciphertext block i
    # (from 0) is nonce + (i + 2) as 4 bytes big endian.
    for i in range(0, len(ciphertext), 16):
        counter = nonce + (i // 16 + 2).to_bytes(4, "big")
        stream = _aes256_encrypt_block(round_keys, counter)
        plain += bytes(c ^ s for c, s in zip(ciphertext[i:i + 16], stream))
    return json.loads(_inflate_raw(bytes(plain)).decode("utf-8"))


# ==================== MangaFire Scraper ====================
class MangaFireScraper(BaseScraper):
    """
    Scraper for MangaFire.to

    Features:
    - JSON API access, signed with a time-based VRF token per request
    - Signing keys read from the site, and read again when it replaces them
    - Encrypted, compressed API answers decoded locally
    - Image descrambling for protected images
    - Multi-language support (en, es, fr, ja, pt, etc.)
    """

    name = "mangafire"
    base_url = BASE_URL
    # Reads the site's signing keys in a headless browser (read_site_keys);
    # everything else is plain HTTP.
    engine = "browser"

    # Supported languages
    LANGUAGES = ['en', 'es', 'es-la', 'fr', 'ja', 'pt', 'pt-br']

    # Every API call is signed in _api_get_json(); API fetches and image
    # downloads all go through the shared request policy
    # (BaseScraper._request) on the plain session.

    # Chapter lists come 100 per page. 100 pages (10,000 chapters) is
    # about ten times the longest real series, so reaching it means the
    # API keeps promising more pages and the list cannot be trusted.
    _MAX_CHAPTER_PAGES = 100

    def __init__(self):
        super().__init__()

        # Use cloudscraper for Cloudflare bypass
        self._use_cloudscraper(
            {'browser': 'chrome', 'platform': 'windows', 'mobile': False}
        )

        self.session.headers.update({
            'User-Agent': BROWSER_USER_AGENT,
            'Referer': f'{self.base_url}/',
            'Accept': 'application/json, text/html, */*',
            'Accept-Language': 'en-US,en;q=0.9',
        })

        # Store page offsets for descrambling during download
        self._current_offsets: Dict[str, int] = {}

    def _extract_id_from_url(self, url: str) -> str:
        """Extract MangaFire title hid from old and current URL formats."""
        path = urlparse(url).path
        if match := re.search(r'/title/([^/-]+)(?:-|$)', path):
            return match.group(1)
        if match := re.search(r'/manga/[^/]+\.([^/.]+)$', path):
            return match.group(1)
        if match := re.search(r'/read/[^/]+\.([^/.]+)/', path):
            return match.group(1)
        if match := re.search(r'/api/(?:v2/)?titles/([^/]+)', path):
            return match.group(1)
        return ''

    def _format_chapter_number(self, value) -> str:
        """Format API chapter numbers without adding trailing .0."""
        if value is None:
            return ''
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value).strip()

    def _split_api_url(self, url: str) -> Tuple[str, List[Tuple[str, str]]]:
        """Split a MangaFire API URL into its full path and its params.

        Any ``vrf`` already on the URL is dropped: a token covers the
        request's *other* parameters, so signing over a previous token
        could never validate.
        """
        parsed = urlparse(url)
        params = [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key != 'vrf'
        ]
        return parsed.path, params

    def _signed_api_url(self, path: str, params: List[Tuple[str, str]],
                        keys: SiteKeys) -> str:
        """Build the request URL: the path and its params in the given
        order, then ``vrf``. The text signed is byte for byte the text
        sent."""
        query = urlencode(params)
        target = f"{path}?{query}" if query else path
        separator = '&' if query else '?'
        return (f"{self.base_url}{target}{separator}"
                f"vrf={sign_api_request(target, keys)}")

    def _read_site_keys(self) -> SiteKeys:
        """Read the site's current keys, from the script its home page
        names."""
        url = f"{self.base_url}/"
        logger.debug("Reading MangaFire's signing keys...")
        response = self._api_get(url, url)
        challenge = self._challenge_kind(response, {})
        if challenge:
            raise MangaFireChallengeError(
                f"MangaFire answered {url} with {challenge} "
                f"(HTTP {response.status_code}) instead of its page"
            )
        if response.status_code != 200:
            raise MangaFireError(
                f"MangaFire returned HTTP {response.status_code} for {url}")
        script = _KEY_SCRIPT_RE.search(
            response.content.decode('utf-8', 'replace'))
        if script is None:
            raise MangaFireTokenError(
                f"Could not read MangaFire's current signing keys: {url} no "
                f"longer names the script that holds them"
            )
        return read_site_keys(script.group())

    @staticmethod
    def _challenge_kind(response, payload: dict) -> Optional[str]:
        """Name the challenge MangaFire answered with instead of data.

        MangaFire's own captcha answers JSON ``{"error":
        "captcha_required"}``; a Cloudflare challenge is an HTML page,
        flagged by the ``cf-mitigated: challenge`` header and the
        ``_cf_chl_opt`` setup only challenge pages carry. Neither is a
        token problem, and re-signing the call cannot get past them.
        """
        if str(payload.get('error') or '').lower() == 'captcha_required':
            return "its captcha check (captcha_required)"
        headers = getattr(response, 'headers', None) or {}
        if str(headers.get('cf-mitigated') or '').lower() == 'challenge':
            return "a Cloudflare challenge"
        body = getattr(response, 'content', b'')
        if isinstance(body, bytes) and b'_cf_chl_opt' in body:
            return "a Cloudflare challenge"
        return None

    def _api_get_json(self, url: str) -> dict:
        """Fetch a MangaFire API endpoint and raise useful scraper errors.

        Signs the call with its ``vrf`` token; a tokenless request is
        answered with HTTP 403 ``{"message": "Missing token."}``. A call
        refused because its key was retired is repeated once with the
        site's current keys. Any other rejected token is not retried: it
        depends only on the request, the keys and the current 10-minute
        period, which the server accepts with a margin of one period
        either way, so signing again would send the same token. An
        encrypted answer is decoded first. A rejection, a challenge, an
        answer that cannot be decoded and any other failure each raise
        their own error; none of them is ever returned as data.
        """
        path, params = self._split_api_url(url)
        keys = _site_keys.get(self._read_site_keys)
        response = self._api_get(url, self._signed_api_url(path, params, keys))
        payload, json_error = self._read_payload(response, url, keys)

        if self._key_retired(response, payload):
            retired = keys
            keys = _site_keys.get(self._read_site_keys, retired=retired)
            if keys != retired:
                response = self._api_get(
                    url, self._signed_api_url(path, params, keys))
                payload, json_error = self._read_payload(response, url, keys)

        status = response.status_code
        info = payload if isinstance(payload, dict) else {}

        challenge = self._challenge_kind(response, info)
        if challenge:
            raise MangaFireChallengeError(
                f"MangaFire answered {url} with {challenge} (HTTP {status}) "
                f"instead of data"
            )

        if status != 200:
            message = f"MangaFire returned HTTP {status} for {url}"
            detail = str(info.get('message') or info.get('error') or '').strip()
            code = str(info.get('code') or '').lower()
            if status == 403 and code == 'token_expired':
                # The server takes a clock up to about one period off, so
                # an expired token means a wrong clock: signing again
                # would give the same token.
                raise MangaFireTokenError(
                    f"{message} (the request's time-based token was refused "
                    f"as expired; check that this computer's date and time "
                    f"are right)"
                )
            if self._key_retired(response, payload):
                raise MangaFireTokenError(
                    f"{message} (MangaFire refused the signing key its own "
                    f"page uses as retired; the site may be in the middle of "
                    f"an update, so try again in a few minutes)"
                )
            if status == 403 and (code in ('invalid_token', 'missing_token')
                                  or 'token' in detail.lower()):
                raise MangaFireTokenError(
                    f"{message} (MangaFire rejected the request's vrf "
                    f"signature: {detail!r}; its signing scheme may have "
                    f"changed)"
                )
            raise MangaFireError(f"{message} ({detail})" if detail else message)

        if json_error is not None:
            raise MangaFireError(
                f"MangaFire returned a non-JSON response for {url}: {json_error}"
            ) from json_error
        if not isinstance(payload, dict):
            raise MangaFireError(
                f"MangaFire returned unexpected JSON for {url}: "
                f"{type(payload).__name__} instead of an object"
            )
        return payload

    @staticmethod
    def _key_retired(response, payload) -> bool:
        """True when a call was refused because the site has replaced the
        key it was signed with."""
        return (response.status_code == 403 and isinstance(payload, dict)
                and str(payload.get('code') or '').lower() == 'key_retired')

    @staticmethod
    def _read_payload(response, url: str, keys: SiteKeys):
        """The answer's JSON value and, for a plain body that is not
        JSON, the parse error; as ``(payload, json_error)``.

        An answer marked ``x-enc: 1`` is decrypted and inflated first;
        one that cannot be decoded raises ``MangaFireError``.
        """
        headers = getattr(response, 'headers', None) or {}
        if str(headers.get('x-enc') or '').strip() == '1':
            try:
                return decode_api_body(response.content, keys.data), None
            except (ValueError, zlib.error) as e:
                raise MangaFireError(
                    f"MangaFire returned a response that could not be "
                    f"decoded for {url}; its encoding may have changed"
                ) from e
        try:
            return response.json(), None
        except ValueError as e:
            return None, e

    def _api_get(self, url: str, request_url: str):
        """Issue one signed API request, mapping transport errors.

        Goes through the shared request policy (``BaseScraper._request``):
        per-source pacing, and retries of 429 / 5xx / connection errors
        that honor Retry-After. A final HTTP error is returned as its
        response rather than raised, so ``_api_get_json`` can still tell
        a rejected signature or a challenge apart and explain it.
        """
        try:
            return self._request(request_url)
        except requests.HTTPError as e:
            if e.response is not None:
                return e.response
            raise MangaFireError(f"MangaFire request failed for {url}: {e}") from e
        except requests.RequestException as e:
            raise MangaFireError(f"MangaFire request failed for {url}: {e}") from e
        except Exception as e:
            raise MangaFireError(f"MangaFire request failed for {url}: {e}") from e

    def _parse_chapter_url(self, chapter_url: str) -> Tuple[str, str, str]:
        """
        Parse chapter URL to extract manga_id, language, and chapter number.

        URL format: https://mangafire.to/read/manga-slug.ID/LANG/chapter-NUM
        Returns: (manga_id, language, chapter_num)
        """
        path = urlparse(chapter_url).path.strip('/')
        parts = path.split('/')

        manga_id = None
        lang = 'en'
        chap_num = '1'

        if parts[:3] == ['api', 'v2', 'chapters'] and len(parts) >= 4:
            return parts[3], lang, chap_num

        # New reader/title URLs carry the title hid before the first dash.
        if len(parts) >= 2 and parts[0] == 'title':
            manga_id = parts[1].split('-', 1)[0]
            for i, part in enumerate(parts):
                if part == 'read' and i + 1 < len(parts):
                    lang = parts[i + 1]
                    break

        # Old reader URLs carry the manga hid after the dot.
        for i, part in enumerate(parts):
            if '.' in part:
                manga_id = part.split('.')[-1]
                if i + 1 < len(parts):
                    lang = parts[i + 1]
                break

        # Find chapter number (last part that starts with 'chapter-')
        for part in reversed(parts):
            if part.startswith('chapter-'):
                chap_num = part.replace('chapter-', '')
                break
            elif part.replace('.', '').isdigit():
                chap_num = part
                break

        return manga_id, lang, chap_num

    def search(self, query: str) -> List[Manga]:
        """Search for manga via MangaFire's JSON API.

        The browse page renders results client-side, but the SPA's own
        /api/v2/titles endpoint returns the search payload directly. The
        keyword is trimmed first: a keyword with a leading or trailing
        space is refused (HTTP 403) instead of searched.
        """
        api_url = (f"{self.base_url}{API_PREFIX}/titles"
                   f"?{urlencode({'keyword': query.strip()})}")
        data = self._api_get_json(api_url)
        items = data.get('data')
        if not isinstance(items, list):
            raise MangaFireError(
                f"MangaFire returned an invalid search response for {api_url}"
            )

        results: List[Manga] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get('title') or '').strip()
            path = item.get('url') or ''
            if not title or not path:
                continue
            full_url = path if path.startswith('http') \
                else f"{self.base_url}/{path.lstrip('/')}"
            poster = item.get('poster') \
                if isinstance(item.get('poster'), dict) else {}
            cover_url = (poster.get('medium') or poster.get('large')
                         or poster.get('small'))
            results.append(Manga(
                title=title, url=full_url, cover_url=cover_url,
            ))
        return results[:10]

    def _chapter_error_message(self, ajax_url: str, data: dict) -> str:
        """Build a concise error from MangaFire/Cloudflare AJAX envelopes."""
        status = data.get('status')
        title = data.get('title') or data.get('error_name') or 'unknown error'
        retry_after = data.get('retry_after')
        retryable = data.get('retryable')

        parts = [f"status={status}", f"reason={title}"]
        if retryable is not None:
            parts.append(f"retryable={retryable}")
        if retry_after is not None:
            parts.append(f"retry_after={retry_after}s")
        return f"MangaFire chapter list unavailable for {ajax_url} ({', '.join(parts)})"

    def get_chapters(self, manga_url: str, language: str = 'en') -> List[Chapter]:
        """Get all chapters for a manga.

        Raises on a fetch failure (network error, Cloudflare 5xx, non-200
        response) instead of returning ``[]``. A swallowed error here is
        indistinguishable from a manga that genuinely has no chapters, which
        made the checker report "No new chapters" during upstream outages and
        silently skip the backup-source fallback. Letting the error propagate
        lets ``check_for_updates`` record a real source error and try the
        backup source instead.
        """
        manga_id = self._extract_id_from_url(manga_url)
        if not manga_id:
            raise ValueError(f"Could not extract manga ID from URL: {manga_url}")

        chapters: List[Chapter] = []
        seen_numbers = set()
        seen_ids = set()

        for page in range(1, self._MAX_CHAPTER_PAGES + 1):
            api_url = (
                f"{self.base_url}{API_PREFIX}/titles/{manga_id}/chapters"
                f"?language={language}&limit=100&page={page}"
            )
            data = self._api_get_json(api_url)
            items = data.get('data')
            if not isinstance(items, list):
                raise MangaFireError(
                    f"MangaFire returned an invalid chapter list for {api_url}"
                )

            new_ids = 0
            for item in items:
                if not isinstance(item, dict):
                    continue
                chapter_id = item.get('id')
                if chapter_id and chapter_id not in seen_ids:
                    seen_ids.add(chapter_id)
                    new_ids += 1
                number = self._format_chapter_number(item.get('number', ''))
                if not chapter_id or not number or number in seen_numbers:
                    continue

                seen_numbers.add(number)
                name = str(item.get('name') or '').strip()
                chapters.append(Chapter(
                    number=number,
                    title=name or f"Chapter {number}",
                    url=f"{self.base_url}{API_PREFIX}/chapters/{chapter_id}",
                ))

            meta = data.get('meta') if isinstance(data.get('meta'), dict) else {}
            # A missing (or null) has_more ends the list, as before; any
            # value but a JSON boolean is a continuation we can't trust.
            has_next = meta.get('has_more')
            if has_next is None or has_next is False:
                return sorted(chapters, key=lambda x: x.numeric)
            if has_next is not True:
                raise MangaFireError(
                    f"MangaFire returned a malformed chapter list continuation "
                    f"for {api_url} (has_more={has_next!r}); the chapter list "
                    f"would be incomplete"
                )
            if not new_ids:
                # An empty or repeated page that still promises more would
                # page forever without adding anything.
                raise MangaFireError(
                    f"MangaFire chapter list for {manga_url} promised another "
                    f"page after page {page}, but page {page} added no new "
                    f"chapters; the chapter list would be incomplete"
                )

        raise MangaFireError(
            f"MangaFire chapter list for {manga_url} still had more pages after "
            f"{self._MAX_CHAPTER_PAGES} pages; refusing an incomplete list"
        )

    def _resolve_chapter_api_url(self, chapter_url: str) -> str:
        """Resolve a saved MangaFire chapter URL to the current chapter API URL."""
        parsed = urlparse(chapter_url)
        if re.search(rf'{API_PREFIX}/chapters/[A-Za-z0-9]+', parsed.path):
            if chapter_url.startswith('http'):
                return chapter_url
            return f"{self.base_url}{parsed.path}"
        if re.search(r'/api/chapters/\d+', parsed.path):
            # The removed interface's link names neither the series nor
            # the chapter number, so it cannot be mapped to a new one.
            raise MangaFireError(
                f"{chapter_url} is a saved link to MangaFire's old interface, "
                f"which the site has removed; check the series again to get "
                f"the current link"
            )

        manga_id, lang, chap_num = self._parse_chapter_url(chapter_url)
        if not manga_id:
            raise MangaFireError(f"Could not parse MangaFire chapter URL: {chapter_url}")

        wanted = self._format_chapter_number(chap_num)
        for chapter in self.get_chapters(f"{self.base_url}/title/{manga_id}", language=lang):
            if chapter.number == wanted:
                return chapter.url

        raise MangaFireError(f"MangaFire chapter {wanted} not found for {manga_id}")

    def get_pages(self, chapter_url: str) -> List[str]:
        """
        Get all page image URLs for a chapter.

        Uses MangaFire's current JSON API. The old AJAX endpoints now return
        the SPA shell instead of chapter/page JSON.
        """
        api_url = self._resolve_chapter_api_url(chapter_url)
        data = self._api_get_json(api_url)
        chapter_data = (
            data.get('data') if isinstance(data.get('data'), dict) else data
        )
        pages = chapter_data.get('pages') if isinstance(chapter_data, dict) else None
        if isinstance(pages, dict):
            pages = pages.get('items')
        if not isinstance(pages, list):
            raise MangaFireError(
                f"MangaFire returned an invalid page list for {api_url}"
            )

        self._current_offsets.clear()
        image_urls = []
        for page in pages:
            if isinstance(page, dict):
                url = page.get('url')
                offset = self._page_offset(page, api_url)
            else:
                url = page
                offset = 0
            if not url:
                continue
            image_urls.append(url)
            if offset > 0:
                self._current_offsets[url] = offset

        return image_urls

    @staticmethod
    def _page_offset(page: dict, api_url: str) -> int:
        """Scramble offset of one page entry; 0 when it is not scrambled.

        The offset is an integer (``offset``, else ``scrambleOffset``) and
        only a positive one means "descramble". A value of any other type
        is refused: a page that is still scrambled is a valid image, so
        nothing downstream would notice and a shuffled page would be
        delivered as a good one.
        """
        for key in ('offset', 'scrambleOffset'):
            value = page.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                raise MangaFireError(
                    f"MangaFire returned an invalid page {key} {value!r} for "
                    f"{api_url}; refusing pages that might stay scrambled"
                )
            if value > 0:
                return value
        return 0

    def download_image(self, url: str, path) -> bool:
        """
        Download and optionally descramble an image.

        If the image has a non-zero offset, it will be descrambled.
        """
        try:
            headers = {
                'Referer': f'{self.base_url}/',
                'User-Agent': BROWSER_USER_AGENT_SHORT,
            }

            # Shared request policy: pacing, transient retries, Retry-After.
            response = self._request(url, headers=headers)

            image_data = response.content
            if not _identifies_as_image(image_data):
                # Same rule as BaseScraper.download_image (#229): a block
                # page or empty body is a failed page, judged on the bytes
                # and never descrambled or written; drop any older file.
                Path(path).unlink(missing_ok=True)
                logger.debug("Failed to download %s: response body is not an image", url)
                return False

            # Check if image needs descrambling
            offset = self._current_offsets.get(url, 0)
            if offset > 0:
                logger.debug("Descrambling image (offset=%s)...", offset)
                image_data = ImageDescrambler.descramble(image_data, offset)

            # Save to file
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(image_data)

            return True

        except ImageTooLargeError:
            # Refused before decoding; the downloader reports it.
            raise
        except Exception as e:
            logger.debug("Failed to download %s: %s", url, e)
            return False
