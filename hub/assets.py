# pyright: strict
"""The pages' files, each named by its version, so a page switch asks the hub for one file: the page itself.

A page links its CSS and scripts with `?v=<version>` and those are cached for good. The scripts are ES modules that
import each other by plain name, so each used to cost a round trip on every page switch, one level of imports after
the other. The page now also carries an import map (plain name -> versioned name) and preloads its whole import tree.
"""
import functools
import hashlib
import json
import os
import re

import settings

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
SHELL = ('cmdk.js',)  # what hub.js, on every page, imports when it is needed

_REF = re.compile(r'((?:href|src)=")([\w-]+\.(?:css|js))(")')
_IMPORT = re.compile(r"""^\s*(?:import|export)\b[^'"\n]*(?:\n[^'"\n]*)*?['"]\./([\w-]+\.js)['"]""", re.M)
_ENTRY = re.compile(r'<script type="module"[^>]*\bsrc="([\w-]+\.js)"')
_CONFIG = 'src="/config.js"'
_FIRST_LINK = '<link rel="stylesheet"'


def version(name: str) -> str:
    """A short version for a web/ file, from its size and change time: changes whenever the file does."""
    try:
        st = os.stat(os.path.join(WEB, name))
    except OSError:
        return ''
    return f'{(st.st_mtime_ns ^ st.st_size) & 0xffffffff:08x}'


def changed() -> int:
    """When any CSS or JS file in web/ last changed."""
    with os.scandir(WEB) as it:
        return max((e.stat().st_mtime_ns for e in it if e.name.endswith(('.css', '.js'))), default=0)


@functools.cache
def config_js() -> bytes:
    """/config.js: this deployment's names, read by every page before its own scripts (the settings are read once, at start)."""
    return ('window.BEACON = ' + json.dumps(settings.browser(), ensure_ascii=False) + ';\n').encode()


@functools.cache
def config_version() -> str:
    return hashlib.sha256(config_js()).hexdigest()[:8]


def modules(entry: str) -> list[str]:
    """Every web/ module `entry` imports, itself not included, nearest first."""
    found: list[str] = []
    todo = [entry]
    while todo:
        try:
            with open(os.path.join(WEB, todo.pop(0)), encoding='utf-8') as f:
                names = _IMPORT.findall(f.read())
        except OSError:
            continue
        new = [n for n in dict.fromkeys(names) if n != entry and n not in found]
        found += new
        todo += new
    return found


def page(html: str) -> str:
    """The page as it is sent: versioned links, the import map and the preloads of its scripts."""
    m = _ENTRY.search(html)
    if m:
        own = modules(m.group(1))
        tree = dict.fromkeys([*own, *SHELL, *(x for s in SHELL for x in modules(s))])
        names = {f'/{n}': f'/{n}?v={version(n)}' for n in tree if version(n)}
        head = (f'<script type="importmap">{json.dumps({"imports": names}, separators=(",", ":"))}</script>\n  '
                + ''.join(f'<link rel="modulepreload" href="{names["/" + n]}">\n  ' for n in own if '/' + n in names))
        html = html.replace(_FIRST_LINK, head + _FIRST_LINK, 1)
    html = html.replace(_CONFIG, f'src="/config.js?v={config_version()}"', 1)
    return _REF.sub(lambda r: f'{r.group(1)}{r.group(2)}?v={version(r.group(2))}{r.group(3)}', html)
