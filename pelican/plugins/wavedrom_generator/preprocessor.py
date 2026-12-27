from __future__ import annotations
import hashlib, logging, os, re, subprocess, tempfile
from markdown import Extension
from markdown.preprocessors import Preprocessor
from pelican.plugins.wavedrom_generator import _settings

logger = logging.getLogger(__name__)

# Matches outer fences of 4+ backticks or tildes (used to show code examples).
# Content inside these is passed through unchanged so nested ```wavedrom
# blocks used as display examples are not rendered.
OUTER_FENCE_RE = re.compile(
    r'^(?P<fence>`{4,}|~{4,})[^\n]*\n.*?^(?P=fence)[ \t]*$',
    re.MULTILINE | re.DOTALL
)

WAVEDROM_FENCE_RE = re.compile(
    r'^(?P<fence>`{3,}|~{3,})[ \t]*wavedrom[ \t]*\n'
    r'(?P<json>.*?)'
    r'^(?P=fence)[ \t]*$',
    re.MULTILINE | re.DOTALL
)

def _apply_outside_fences(text, func):
    """Apply func only to segments outside 4+ backtick/tilde outer fences."""
    result = []
    last = 0
    for m in OUTER_FENCE_RE.finditer(text):
        result.append(func(text[last:m.start()]))
        result.append(m.group())
        last = m.end()
    result.append(func(text[last:]))
    return ''.join(result)

class WaveDromPreprocessor(Preprocessor):
    def run(self, lines):
        text = '\n'.join(lines)
        text = _apply_outside_fences(text, lambda t: WAVEDROM_FENCE_RE.sub(self._replace, t))
        return text.split('\n')

    def _replace(self, match):
        return _render_or_cached(match.group('json').strip())

class WaveDromExtension(Extension):
    def extendMarkdown(self, md):
        md.preprocessors.register(WaveDromPreprocessor(md), 'wavedrom_block', 27)

def makeExtension(**kwargs):
    return WaveDromExtension(**kwargs)

def _render_or_cached(json_content):
    content_path = _settings.get('CONTENT_PATH', 'content')
    cli = _settings.get('WAVEDROM_CLI', 'wavedrom-cli')
    h = hashlib.md5(json_content.encode()).hexdigest()
    filename = f'wavedrom_{h}.svg'
    svg_path = os.path.join(content_path, 'images', 'wavedrom', filename)

    if os.path.exists(svg_path):
        return _img_ref(filename)

    # Render beside the cache and move into place on success, so a failed or
    # killed renderer never leaves a partial SVG that later builds would reuse.
    part_path = f'{svg_path[:-4]}.{os.getpid()}.part.svg'
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write(json_content)
            tmp_path = f.name
        r = subprocess.run(
            [cli, '-i', tmp_path, '-s', part_path],
            capture_output=True, text=True, timeout=30
        )
        if r.returncode != 0:
            logger.warning('wavedrom: CLI failed: %s', r.stderr.strip())
            return _fallback(json_content)
        if not os.path.exists(part_path):
            logger.warning('wavedrom: renderer wrote no output for %s', filename)
            return _fallback(json_content)
        os.replace(part_path, svg_path)
        logger.info('wavedrom: rendered %s', filename)
        return _img_ref(filename)
    except FileNotFoundError:
        logger.warning('wavedrom: wavedrom-cli not found. Install with: npm install -g wavedrom-cli')
        return _fallback(json_content)
    except subprocess.TimeoutExpired:
        logger.warning('wavedrom: timed out')
        return _fallback(json_content)
    finally:
        if os.path.exists(part_path):
            os.unlink(part_path)
        if tmp_path:
            try: os.unlink(tmp_path)
            except OSError: pass

def _img_ref(filename):
    return f'![WaveDrom timing diagram]({{static}}/images/wavedrom/{filename})'

def _fallback(json_content):
    return f'```json\n{json_content}\n```'
