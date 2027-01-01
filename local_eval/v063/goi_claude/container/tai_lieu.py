"""Runs in the task container. Extracts the text of every input document and renders
what can only be read by eye. No interpretation of the content.

tai_lieu.py list <json list of roots or files>
    -> JSON: {files: [...], texts: {path: text}, visual: [{path, page, pages, image, w, h}]}
tai_lieu.py show <json list of image paths>
    -> one JSON line {image, data} per picture
"""

import base64
import csv
import hashlib
import json
import re
import struct
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OUT = Path('/tmp/doc')
PICTURES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}
PLAIN = {'.txt', '.csv', '.tsv', '.json', '.xml', '.md', '.log', '.ini', '.conf', '.cfg', '.yaml', '.yml', '.env', '.html', '.eml', '.toml', '.properties', ''}


def run(*command, limit=25):
    return subprocess.run(command, capture_output=True, timeout=limit).stdout


def docx(path):
    lines = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if re.match(r'word/(document|header\d*|footer\d*|footnotes|comments)\.xml', n)):
            root = ET.fromstring(z.read(name))
            ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            for p in root.iter(ns + 'p'):
                text = ''
                for r in p.iter(ns + 'r'):
                    part = ''.join(t.text or '' for t in r.iter(ns + 't'))
                    struck = r.find(f'{ns}rPr/{ns}strike') is not None and part.strip()
                    text += f'[gạch]{part}[/gạch]' if struck else part
                if text.strip():
                    lines.append(text)
        pictures = [n for n in z.namelist() if n.startswith('word/media/') and Path(n).suffix.lower() in PICTURES]
        found = []
        for n in pictures:
            target = OUT / 'nhung' / (re.sub(r'\W', '_', str(path)) + '_' + Path(n).name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(n))
            found.append(target)
    return '\n'.join(lines), found


def png_size(path):
    head = Path(path).read_bytes()[:24]
    return struct.unpack('>II', head[16:24]) if head[:8] == b'\x89PNG\r\n\x1a\n' else (0, 0)


def picture(source, label, page, pages):
    """Normalized PNG. Small photos are enlarged, that gives the model more detail to read."""
    name = hashlib.sha1(f'{label}#{page}'.encode()).hexdigest()[:12]
    target = OUT / 'anh' / f'{name}.png'
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        size = run('identify', '-format', '%w %h ', str(source) + '[0]').split()
        w, h = (int(size[0]), int(size[1])) if len(size) > 1 else (1000, 1000)
        scale = min(1500 / max(w, h), 2.0)
        run('convert', str(source) + '[0]', '-auto-orient', '-background', 'white', '-flatten', '-filter', 'Lanczos', '-resize', f'{max(5, round(scale * 100))}%', '-strip', str(target))
    w, h = png_size(target) if target.exists() else (0, 0)
    return {'path': label, 'page': page, 'pages': pages, 'image': str(target), 'w': w, 'h': h}


def read(path):
    """(text or None, [picture records])"""
    kind = path.suffix.lower()
    label = str(path)
    if kind in PICTURES:
        return None, [picture(path, label, 1, 1)]
    if kind == '.pdf':
        text = run('pdftotext', '-layout', label, '-').decode('utf8', 'replace').strip()
        info = run('pdfinfo', label).decode('utf8', 'replace')
        pages = int((re.search(r'Pages:\s*(\d+)', info) or [0, 1])[1])
        images = run('pdfimages', '-list', label).decode('utf8', 'replace').splitlines()[2:]
        # Text layer present: pictures matter only when large (stamp, scanned page inside).
        big = {int(l.split()[0]) for l in images if len(l.split()) > 4 and l.split()[3].isdigit() and int(l.split()[3]) * int(l.split()[4]) > 40000}
        wanted = [n for n in range(1, min(pages, 30) + 1) if len(text) < 40 or n in big]
        shots = []
        for n in wanted:
            base = OUT / 'pdf' / f"{hashlib.sha1(label.encode()).hexdigest()[:12]}_{n}"
            base.parent.mkdir(parents=True, exist_ok=True)
            run('pdftoppm', '-r', '120', '-f', str(n), '-l', str(n), '-singlefile', '-png', label, str(base))
            if Path(f'{base}.png').exists():
                shots.append(picture(f'{base}.png', label, n, pages))
        return text or None, shots
    if kind == '.docx':
        text, media = docx(path)
        return text, [picture(m, f'{label}!{m.name}', 1, 1) for m in media]
    if kind in PLAIN or path.stat().st_size < 200_000:
        raw = path.read_bytes()[:400_000]
        if b'\x00' in raw[:2000]:
            return None, []
        for code in ('utf-8-sig', 'cp1258', 'latin-1'):
            try:
                return raw.decode(code), []
            except UnicodeDecodeError:
                pass
    return None, []


def listing(roots):
    files, texts, visual, hashes = [], {}, [], {}
    paths = []
    for root in roots:
        base = Path(root)
        paths += sorted(p for p in base.rglob('*') if p.is_file()) if base.is_dir() else [base] if base.is_file() else []

    def one(p):
        try:
            return p, *read(p), ''
        except Exception as exc:
            return p, None, [], str(exc)[:120]

    documents = [p for p in paths if p.stat().st_size < 30_000_000][:400]
    with ThreadPoolExecutor(6) as pool:
        for p, text, shots, error in pool.map(one, documents):
            if p.stat().st_size < 30_000_000:
                hashes.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), []).append(str(p))
            if text is not None:
                texts[str(p)] = text
            visual += shots
            files.append({'path': str(p), 'size': p.stat().st_size, 'chars': len(text or ''), 'pictures': len(shots), 'error': error})
    known = {f['path'] for f in files}
    files += [{'path': str(p), 'size': p.stat().st_size, 'chars': 0, 'pictures': 0, 'error': 'chưa đọc'} for p in paths if str(p) not in known]
    return {'files': files, 'texts': texts, 'visual': visual, 'same': [v for v in hashes.values() if len(v) > 1]}


if __name__ == '__main__':
    mode, raw = sys.argv[1:3]
    if mode == 'list':
        OUT.mkdir(parents=True, exist_ok=True)
        result = listing(json.loads(raw))
        texts = {}
        for path, text in result['texts'].items():
            target = OUT / 'chu' / (path.strip('/').replace('/', '__') + '.txt')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, 'utf8')
            texts[path] = text[:12000]
        result['texts'] = texts
        print(json.dumps(result, ensure_ascii=False))
    else:
        for path in json.loads(raw):
            print(json.dumps({'image': path, 'data': base64.b64encode(Path(path).read_bytes()).decode()}))
