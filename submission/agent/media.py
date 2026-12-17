"""A catalog of what every image and video in the dataset shows. Built once, then reused by every request.

python -m agent.media [--cap USD]     (only needed when a media file is new or changed)
"""
import argparse
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .evidence import DATA, rows
from .models import GEMINI, Client

CATALOG = Path(__file__).with_name('media_catalog.json')
TEXT, LIST = {'type': 'string'}, {'type': 'array', 'items': {'type': 'string'}}
ASK = """Describe this advertising {kind} for an analyst who cannot see it. Report only what is visible or audible. Do not guess at intent or performance.
{extra}- on_screen_text: every readable word on screen, exactly as written. Use [] if there is none.
- shows: people, hands, products, how many of each, framing, setting, colours and any app screen or interface control in view. Be specific enough to tell this {kind} from a near-copy."""
VIDEO = """The sheets show frames from the same video with the true time in seconds printed above each frame. Take every time from those labels, never from your own sense of the video.
- scenes: cover the whole video in order without gaps, from 0 to {length}. Start a new scene at every cut, or when a new screen, control or text appears. The camera cuts at: {cuts}.
- audio: speech word for word if there is any, then music or sound in a few words.
"""


def schema(video):
    shot = dict(shows=TEXT, on_screen_text=LIST)
    if not video:
        return _obj(shot)
    scene = _obj(dict(start_s={'type': 'number'}, end_s={'type': 'number'}, **shot))
    return _obj(dict(scenes={'type': 'array', 'items': scene}, audio=TEXT))


def _obj(props):
    return {'type': 'object', 'additionalProperties': False, 'required': list(props), 'properties': props}


def part(path):
    """One media file as a message part."""
    data = base64.b64encode((DATA / path).read_bytes()).decode()
    return {'type': 'video_url', 'video_url': {'url': 'data:video/mp4;base64,' + data}} if path.endswith('.mp4') else \
        {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + data}}


def sheets(path, step=.5, across=4, down=2):
    """Frames every half second and right after each cut, with their true times printed above them."""
    import cv2
    import numpy as np
    video = cv2.VideoCapture(str(DATA / path))
    fps = video.get(cv2.CAP_PROP_FPS)
    frames, last, cuts = [], None, []
    while True:
        ok, frame = video.read()
        if not ok:
            break
        t, small = len(frames) / fps, cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV), (32, 32)).astype(float)
        if last is not None and np.abs(small - last).mean() > 22 and (not cuts or t - cuts[-1] > .3):
            cuts.append(t)
        last = small
        frames.append(frame)
    length = len(frames) / fps
    times = sorted({round(k * step, 2) for k in range(int(length / step) + 1)} | {round(c + .07, 2) for c in cuts})
    tiles = []
    for t in times:
        f = frames[min(int(round(t * fps)), len(frames) - 1)]
        f = cv2.resize(f, (360, int(f.shape[0] * 360 / f.shape[1])))
        bar = np.full((36, 360, 3), 255, np.uint8)
        cv2.putText(bar, f'{t:.2f} s', (8, 28), cv2.FONT_HERSHEY_SIMPLEX, .9, (0, 0, 200), 2)
        tiles.append(np.vstack([bar, f]))
    tiles += [np.full_like(tiles[0], 255)] * (-len(tiles) % (across * down))
    out = []
    for i in range(0, len(tiles), across * down):
        page = tiles[i:i + across * down]
        out.append(cv2.imencode('.jpg', np.vstack([np.hstack(page[k:k + across]) for k in range(0, len(page), across)]), [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes())
    return out, round(length, 2), [round(c, 2) for c in cuts]


def digest(path):
    return hashlib.sha256((DATA / path).read_bytes()).hexdigest()[:16]


def describe(client, path):
    video = path.endswith('.mp4')
    pages, length, cuts = sheets(path) if video else ([], None, None)
    extra = VIDEO.format(length=length, cuts=', '.join(f'{c} s' for c in cuts) or 'none') if video else ''
    ask = ASK.format(kind='video' if video else 'image', extra=extra)
    frames = [{'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(x).decode()}} for x in pages]
    for attempt in range(3):        # a broken answer is asked for again, a little less deterministic
        row = client.call(f'media.v2.{digest(path)}' + (f'.again{attempt}' if attempt else ''), GEMINI, dict(
            messages=[{'role': 'user', 'content': [{'type': 'text', 'text': ask}, part(path), *frames]}], temperature=.2 * attempt, max_tokens=9000, reasoning={'effort': 'medium'},
            response_format={'type': 'json_schema', 'json_schema': {'name': 'media', 'strict': True, 'schema': schema(video)}}), max_out=9000, max_in=20000)
        if row['status'] != 200:
            raise RuntimeError(f"{path}: {row['status']} {row.get('error')}")
        try:
            out = dict(json.loads(row['answer']), sha=digest(path))
            break
        except ValueError:
            out = None
    if out is None:
        raise RuntimeError(f'{path}: no readable description')
    return dict(out, length_s=length, cuts_s=cuts) if video else out


def load():
    """The catalog, refusing entries whose file has changed since it was described."""
    out = json.loads(CATALOG.read_text(encoding='utf-8')) if CATALOG.exists() else {}
    return {p: x for p, x in out.items() if (DATA / p).exists() and digest(p) == x['sha']}


def used_for_catalog():
    """Tells whether a ledger call described a file in the current catalog. Answers cut off before a retry count, because they were paid for."""
    current = {x['sha'] for x in load().values()}
    return lambda call: call.startswith('media.v2.') and call.split('.')[2] in current


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('--cap', type=float, default=.3)
    a.add_argument('--only')
    a = a.parse_args()
    client = Client(Path(__file__).parents[1] / 'runs/ledger.jsonl', a.cap)
    out = load()
    todo = sorted({p for x in rows("select media_path from ads_db.ads where media_path<>''") for p in x['media_path'].split('\n')} - set(out))
    todo = [p for p in todo if not a.only or a.only in p]
    with ThreadPoolExecutor(3) as pool:
        for p, x in zip(todo, pool.map(lambda p: describe(client, p), todo)):
            out[p] = x
            CATALOG.write_text(json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True), encoding='utf-8', newline='\n')
    print(len(out), 'files described, spent', round(client.spent(), 4))
