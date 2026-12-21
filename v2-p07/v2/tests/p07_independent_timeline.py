"""Independent P07 timeline and geometry cases. No services, database, browser or model required.

Use the product's private Python with -I -B -X utf8. Optional --patch-dir points
to one retained patch-r2-style synthetic evidence folder. The optional --out
creates a NEW JSON file only. Each failing or unexpected case yields exit 1.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve()
PRODUCT = HERE.parents[1]
sys.path.insert(0, str(PRODUCT))

from PIL import Image

from atelier2.common import Fault
from atelier2.scenelab_compile import compile_scene
from atelier2.scenelab_diff import assert_branch, assert_locked, propagate
from atelier2.scenelab_draw import render
from atelier2.scenelab_exchange import import_snapshot
from atelier2.scenelab_model import is_later, validate
from atelier2.scenelab_samples import sample


def fingerprint():
    files = [HERE, *(PRODUCT / 'atelier2').glob('scenelab*.py'),
             *(PRODUCT / 'web').glob('scene*.js'), PRODUCT / 'web/patch.js',
             PRODUCT / 'atelier2/scene_patch.py', PRODUCT / 'atelier2/scene_montage.py',
             PRODUCT / 'world-kit/snapshots/roof.json', PRODUCT / 'world-kit/snapshots/02-take.json']
    return {p.relative_to(PRODUCT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


def picture(c):
    with render(c) as im:
        return sha256(im.tobytes()).hexdigest()[:16]


def snapshot(name):
    p = PRODUCT / 'world-kit/snapshots' / (name + '.json')
    return import_snapshot(json.loads(p.read_text('utf-8')))


def issues(c):
    return sorted({s['code'] for s in c['issues']})


def audit(patch_dir=None):
    cases = {}

    def record(key, ok, **data):
        cases[key] = dict(ok=bool(ok), **data)

    def group(fn):
        try:
            fn()
        except Exception as err:
            record(fn.__name__, False, unexpected=type(err).__name__, code=getattr(err, 'code', None))

    @group
    def dimensions():
        doc = sample('roof')
        doc['place']['floor'] = 25
        c = compile_scene(doc, 'stand')
        g = c['geometry']
        clear = [p['aboveRailCm'] for p in g['people']]
        top = g['rail']['topCm']
        correct_y = 400 - (25 + 110 - 98) * 800 / 260
        record('E_floor_offset', c['ready'] and clear == [51, 45] and top == 110 and
               abs(g['rail']['topPx'] - correct_y) < 1e-6,
               relativeTop=top, absoluteFloor=g['floorCm'], clear=clear)
        # Static guards detect the former expressions, not rendered DOM behaviour.
        js = (PRODUCT / 'web/scene_view.js').read_text('utf-8')
        double = bool(re.search(r'g\.rail\.topCm\s*-\s*g\.floorCm', js))
        record('UI_floor_static', not double, oldExpression=double,
               previousDisplay=top-g['floorCm'] if double else None, expected=110)
        rows = []
        actor = doc['shots'][1]['cast'][1]
        for angle in [0, 30, None]:
            actor['lean'] = angle
            cc = compile_scene(doc, 'lean')
            p = cc['geometry']['people'][1]
            rows.append(dict(input=angle, effective=p['leanDeg'], y=p['headCm'], rgb=picture(cc)))
        record('E_zero_lean', rows[0]['effective'] == 0 and rows[0]['y'] == 180 and
               abs(rows[1]['effective']) == 30 and rows[0]['rgb'] != rows[1]['rgb'], samples=rows)

    @group
    def occlusion():
        doc = sample('roof')
        doc['place']['floor'] = 25
        for reversed_camera in (False, True):
            doc['shots'][0]['camera']['reverse'] = reversed_camera
            tests = []
            for depth in (-24, 24):
                doc['place']['railDepth'] = depth
                c = compile_scene(doc, 'stand')
                g = c['geometry']
                x = round(g['people'][0]['footPx'][0])
                y = round(g['rail']['topPx'] + 4)
                with render(c) as im:
                    sample_pixel = im.getpixel((x, y))
                    rail_pixel = im.getpixel((10, y))
                    colour_diff = sum(abs(a-b) for a, b in zip(sample_pixel, rail_pixel))
                    front = (-depth if reversed_camera else depth) < 0
                    tests.append(dict(depth=depth, xy=[x, y], front=front,
                                      crossing=sample_pixel, edge=rail_pixel, matches=colour_diff <= 15,
                                      rgb=sha256(im.tobytes()).hexdigest()[:16]))
            record('E_rail_' + ('reverse' if reversed_camera else 'front'),
                   all(t['matches'] == t['front'] for t in tests) and tests[0]['rgb'] != tests[1]['rgb'],
                   samples=tests)

    @group
    def w1():
        doc = snapshot('roof')
        original = compile_scene(doc)
        next(x for x in doc['shots'][0]['facts'] if x['property'] == 'rail_top_cm')['value'] = 90
        c = compile_scene(doc)
        changed = [k for k in ('draw', 'director', 'judge', 'facts', 'geometry', 'selection', 'sources')
                   if c[k] != original[k]]
        # A conflict may stop the run or an explicitly resolved input may yield 90.
        record('C_rail_fact', original['ready'] and (not c['ready'] or (
            c['geometry']['rail']['topCm'] == 90 and '90' in c['draw'] and '90' in c['director'])),
            ready=c['ready'], issues=issues(c), top=c['geometry']['rail']['topCm'], changed=changed,
            before=picture(original), after=picture(c))
        doc = snapshot('02-take')
        original = compile_scene(doc)
        next(x for x in doc['shots'][0]['facts'] if x['property'] == 'location')['value'] = 'taozi'
        c = compile_scene(doc)
        record('C_location_fact', original['ready'] and not c['ready'], ready=c['ready'], issues=issues(c),
               holder=c['geometry']['props'][0]['holder'], locationFact='taozi')
        js = (PRODUCT / 'web/scene.js').read_text('utf-8')
        rename = js[js.find('editId(path)'):js.find('addEntity(person)')]
        stale = ('item.holder===old' in rename and '.location' not in rename and 'item[' not in rename)
        record('UI_rename_static', not stale, oldRenamePattern=stale,
               originalLocation=doc['shots'][0]['props'][0].get('location'))

    @group
    def absent():
        doc = sample('roof')
        doc['place']['status'] = 'absent'
        c = compile_scene(doc)
        record('C_absent_place', not c['ready'] or (
            doc['place']['name'] not in c['draw'] and c['geometry']['place'] != 'roof'),
            ready=c['ready'], issues=issues(c), asserted=doc['place']['name'] in c['draw'])
        doc = sample('roof')
        del doc['people'][1]['height']
        doc['shots'][0]['facts'] = [dict(id='declared', subject='qingxi', property='standing_height_cm',
                                         status='confirmed', value=155, use='visible')]
        c = compile_scene(doc)
        destinations = [s['to'] for s in c['sources'] if '/facts/' in s['path']]
        record('C_lone_height_fact', not c['ready'] or (
            '155' in c['draw'] and '155' in c['director']) or not any(destinations),
            ready=c['ready'], issues=issues(c), says155='155' in c['draw'], destinations=destinations)

    @group
    def dates():
        doc = sample('bookmark')
        first, back = doc['shots'][0], doc['shots'][2]
        first['time'], back['time'] = '19:57', '16:03'
        draft = deepcopy(doc)
        draft['shots'][0]['props'][0]['cover'] = '#123456'
        late = is_later(first, back)
        c = compile_scene(doc, 'lookback')
        try:
            result = propagate(doc, draft, 'day13', 'fork')
            applied = [row['shot'] for row in result['applied']]
        except Fault as err:
            if err.code not in ('future_reference', 'future_history'):
                raise
            applied = []
        record('F_recalled_clock', late and not c['ready'] and 'lookback' not in applied,
               late=late, ready=c['ready'], issues=issues(c), applied=applied)
        first['time'] = '16:02'
        record('F_recalled_earlier', not is_later(first, back) and validate(doc)['valid'])

    @group
    def outfits():
        doc = sample('library')
        for s, key in zip(doc['shots'][1:], ('outfit-a', 'outfit-b', 'outfit-b')):
            s['cast'][1]['outfitId'] = key
        draft = deepcopy(doc)
        draft['shots'][1]['cast'][1].update(outfit='红色开衫', outfitId='outfit-c')
        result = propagate(doc, draft, 'take', 'red')
        kept = all(doc['shots'][i]['cast'][1] == result['doc']['shots'][i]['cast'][1] for i in (2, 3))
        record('F_outfit_pair', kept and any(x['shot']=='offer' for x in result['choices']),
               pairs=[[s['cast'][1]['outfit'],s['cast'][1]['outfitId']] for s in result['doc']['shots'][1:]],
               applied=result['applied'], choices=[x['code'] for x in result['choices']])

    @group
    def identity():
        doc = sample('other')
        points = []
        for s in doc['shots']:
            c = compile_scene(doc, s['id'])
            p = next(x for x in c['geometry']['props'] if x['id'] == 'copy-a')
            points.append([round(n, 2) for n in p['centrePx']])
        record('F_shelf_copy', all(s['camera'] == doc['shots'][0]['camera'] for s in doc['shots']) and
               max(abs(u-v) for pt in points for u,v in zip(points[0], pt)) < 1,
               copyA=points, frames=[s['id'] for s in doc['shots']])

    @group
    def controls():
        doc = sample('library')
        doc['shots'][3]['locked'] = True
        original = deepcopy(doc)
        draft = deepcopy(doc)
        draft['shots'][1]['props'][0]['cover'] = '#D54855'
        result = propagate(doc, draft, 'take', 'red')
        frames = result['doc']['shots']
        untouched = (doc == original and frames[0] == original['shots'][0] and frames[3] == original['shots'][3])
        record('F_locked', untouched and frames[2]['props'][0]['cover'] == '#D54855' and
               any(x['code'] == 'locked' for x in result['choices']),
               untouched=untouched, conflicts=[x['code'] for x in result['choices']])
        draft = deepcopy(doc)
        draft['people'][1]['height'] += 5
        try:
            assert_locked(doc, draft)
        except Fault as err:
            record('F_locked_profile', err.code == 'scene_locked', code=err.code)
        else:
            record('F_locked_profile', False)
        draft = deepcopy(doc)
        draft['shots'][0]['request'] += '改写前序。'
        try:
            assert_branch(doc, draft, 'take')
        except Fault as err:
            record('F_prefix', err.code == 'scene_prefix', code=err.code)
        else:
            record('F_prefix', False)
        doc = sample('library')
        doc['shots'][2]['props'][0]['identity'] = 'unknown'
        draft = deepcopy(doc)
        draft['shots'][1]['props'][0]['cover'] = '#D54855'
        result = propagate(doc, draft, 'take', 'red')
        record('F_unknown_instance', result['doc']['shots'][2:] == doc['shots'][2:] and
               any(x['code'] == 'identity' for x in result['choices']),
               conflicts=[x['code'] for x in result['choices']])

    @group
    def patch():
        if not patch_dir:
            return
        # Independently reconstruct this known 68 x 47 selection from the retained
        # RGBAs. Do not ask the scene API or its edit implementation for a mask.
        records = json.loads((patch_dir / 'records.json').read_text('utf-8'))['cases']['pixels']
        x, y, w, h = 565, 390, 68, 47
        reference = patch_dir / 'offer-original.png'
        with Image.open(reference) as im:
            original = im.convert('RGBA')
        cropped = original.crop((x, y, x+w, y+h))
        with Image.open(patch_dir / 'cover-crop.png') as im:
            same_crop = cropped.tobytes() == im.convert('RGBA').tobytes()
        record('X1_crop', same_crop and sha256(reference.read_bytes()).hexdigest() == records[0]['result'])
        for i, name in enumerate(('tint', 'replaced'), 1):
            location = patch_dir / ('offer-' + name + '.png')
            with Image.open(location) as im:
                actual = im.convert('RGBA')
            changed = 0
            bad = 0
            # Each RGBA pixel occupies four bytes. Equality is independent of endianness.
            before = memoryview(original.tobytes()).cast('I')
            after = memoryview(actual.tobytes()).cast('I')
            for n, (a, b) in enumerate(zip(before, after)):
                if a != b:
                    row, col = divmod(n, original.width)
                    if x <= col < x+w and y <= row < y+h:
                        changed += 1
                    else:
                        bad += 1
            meta = records[i]
            record('X1_' + name, actual.size == original.size and bad == 0 and
                   changed == meta['editedPixels'] > 0 and meta['box'] == [x, y, w, h] and
                   sha256(location.read_bytes()).hexdigest() == meta['result'],
                   insideChanges=changed, outsideChanges=bad, protected=original.width*original.height-w*h)
    return cases


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--patch-dir', type=Path)
    ap.add_argument('--out', type=Path)
    args = ap.parse_args()
    if args.out and args.out.suffix.lower() != '.json':
        ap.error('--out requires a new JSON filename')
    files = fingerprint()
    cases = audit(args.patch_dir)
    if files != fingerprint():
        cases['source_changed_during_check'] = {'ok': False}
    failed = [k for k, v in cases.items() if not v['ok']]
    report = dict(status='fail' if failed else 'pass', checks=len(cases), failed=failed,
                  scope='Synthetic in-memory Python. UI guards are static only. X1 rechecks retained PNGs only.',
                  files=files, cases=cases)
    raw = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with args.out.open('x', encoding='utf-8', newline='\n') as f:
            f.write(raw + '\n')
    print(raw)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
