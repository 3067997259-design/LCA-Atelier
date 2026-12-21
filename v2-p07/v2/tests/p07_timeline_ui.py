"""P07 continuous-shot editor checks using only synthetic inputs and a private Chromium profile.

Run with the product's private Python -I -B -X utf8. TMP and TEMP must point to
an empty dedicated D: test parent, never an author workspace. Use --snapshot
to select the sibling .check-timeline copy for concurrent development.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time


def require(value, reason):
    if not value:
        raise AssertionError(reason)


HERE = Path(__file__).resolve()
PRODUCT = HERE.parents[1]
PORT = 19287


def configure(snapshot):
    global App, browser, click, close, guide, submit, hash_value, version, instance_start
    global port_free, V, visit, fingerprint, EDITION_MARK
    path = PRODUCT.parent / '.check-timeline' if snapshot else PRODUCT
    require(path.is_dir() and path.resolve() == path and not path.is_junction(), 'unexpected product path')
    sys.path[:0] = [str(path / 'tests'), str(path)]
    from p07_support import App, version, V, PY, hash_value, fingerprint
    from p07_ui import browser, click, close, guide, submit
    from p07_qa_lab import instance_start, port_free
    from atelier2.control import visit
    from atelier2.common import EDITION_MARK
    require(V == path and Path(sys.executable).resolve() == PY.resolve(), 'private interpreter required')
    require(sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode, 'use -I -B -X utf8')


def topology(doc):
    return [[s['id'], s['step'], s.get('previous'), s.get('time'), s.get('locked', False)]
            for s in doc['shots']]


def broken(doc):
    """Independent check of the explicit edges. Parallel views may share a step."""
    seen, bad = {}, []
    for frame in doc['shots']:
        name, prev = frame['id'], frame.get('previous')
        if prev:
            if prev not in seen:
                bad.append([name, 'predecessor_not_earlier'])
            else:
                first = seen[prev]
                if first['step'] > frame['step']:
                    bad.append([name, 'descending_step'])
                for attr in ('day', 'asOfDay'):
                    a, b = first.get(attr) or first.get('day'), frame.get(attr) or frame.get('day')
                    if a and b and (a > b or (a == b and first.get('time') and frame.get('time')
                                                  and first['time'] > frame['time'])):
                        bad.append([name, 'later_' + attr])
        seen[name] = frame
    return bad


def boundary(app, folder):
    require(folder.resolve() == folder and app.home.parent == folder and app.home.resolve() == app.home,
            'unexpected scratch workspace')
    require(app.home.name.startswith('atelier-test-') and app.port == PORT, 'wrong workspace or port')
    require((app.home / 'edition.p07').read_bytes() == EDITION_MARK, 'wrong workspace edition')
    db = app.home / 'atelier.sqlite'
    require(db.is_file() and db.resolve() == db and db.stat().st_nlink == 1, 'wrong database')
    return db


def counts(app, folder):
    db = boundary(app, folder)
    with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as con:
        return {table: con.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                for table in ('scene_projects', 'scene_revisions', 'runs', 'external_actions')}


def check_owner(app, folder, stamp):
    boundary(app, folder)
    info = visit(app.home)
    require(info['pid'] == stamp['pid'] == app.pid and info['port'] == PORT and
            instance_start(app.pid) == stamp['created'] and stamp['created'], 'server ownership changed')


class Walk:
    def __init__(self, app, page, report, out):
        self.app, self.p, self.data, self.out = app, page, report, out
        self.mode = 'begin'
        self.p.locator('[data-tab=scenes]').click()
        self.p.locator('#sc-new, [data-sc=home]').first.wait_for()

    def record(self, name, passed, **more):
        self.data['checks'][name] = dict(ok=bool(passed), **more)
        print(name, 'pass' if passed else 'FAIL', flush=True)

    def snap(self, name):
        if self.out:
            data = self.p.screenshot(type='jpeg', quality=64, animations='disabled')
            total = sum(p.stat().st_size for p in self.out.parent.rglob('*') if p.is_file())
            if len(data) + total < 3_900_000:
                (self.out / (name + '.jpg')).write_bytes(data)

    def loc(self, sel):
        return self.p.locator(sel)

    def button(self, cmd):
        return self.loc('#scenes [data-sc="' + cmd + '"]')

    def field(self, i, key):
        return self.loc(f'[data-path="shots.{i}.{key}"]')

    def show(self, key, rev=None):
        extra = ('--rev', rev) if rev else ()
        return self.app.cli('scene', 'show', key, *extra)

    def open(self, key):
        click(self.p, 'open', key)
        self.loc(f'#sc-list .sc-project.on[data-key="{key}"]').wait_for()
        guide(self.p)
        click(self.p, 'group', 'shot')

    def shot(self, index):
        click(self.p, 'shot', index)
        self.field(index, 'title').wait_for()
        guide(self.p)

    def num(self):
        return self.loc('#sc-frames .sc-frame').count()

    def selected(self):
        return self.button('shot-id').inner_text().strip()

    def message(self):
        toast = self.loc('#toast')
        return toast.inner_text()[:115] if toast.is_visible() else ''

    def save(self, rev, ctrl=False):
        if ctrl:
            self.p.keyboard.press('Control+s')
        else:
            click(self.p, 'save')
        self.loc(f'#sc-saved [data-sc=revisions]:text-is("r{rev}")').wait_for()
        guide(self.p)

    def skip_or_save(self, key):
        """Allow early refusal of structural edits, compare only the resulting committed revision."""
        if self.button('save').is_enabled():
            # An earlier rejected edit may have left a transient error on screen.
            self.loc('#toast.bad:not([hidden])').wait_for(state='hidden')
            click(self.p, 'save')
            self.p.wait_for_function("""() => document.querySelector('[data-sc=save]').disabled ||
                document.querySelector('#toast.bad:not([hidden])') || document.querySelector('#modal[open]')""")
            if self.loc('#modal[open]').count():
                close(self.p)
            guide(self.p)
        return self.show(key)

    def discard(self):
        if self.button('save').is_enabled():
            click(self.p, 'home')
            self.loc('#modal[open] button[type=submit]').wait_for()
            submit(self.p)
            self.loc('[data-sc=sample]').first.wait_for()

    def new_blank(self):
        self.mode = 'new_blank'
        p = self.p
        click(p, 'sample', 'blank')
        guide(p)
        key = self.loc('.sc-title').get_attribute('title')
        before = self.show(key, 1)
        self.field(0, 'request').fill('空镜，沿墙的窗格正落在地面。')
        self.field(0, 'title').fill('窗与影')
        click(p, 'add-shot')
        self.field(1, 'request').fill('镜头转向屋檐，地面留着同一格窗影。')
        self.field(1, 'title').fill('空镜 · 回望')
        self.field(1, 'time').fill('12:01')
        guide(p)
        self.save(2, ctrl=True)
        row = self.show(key)
        frames = row['doc']['shots']
        self.record('blank_append', len(frames) == 2 and frames[1]['previous'] == frames[0]['id'] and
                    frames[1]['step'] == 2 and frames[1]['day'] == frames[0]['day'] and
                    not broken(row['doc']) and self.show(key, 1)['doc'] == before['doc'],
                    frames=topology(row['doc']), oldDigest=hash_value(before['doc']))
        click(p, 'sequence')
        pair = self.loc('#modal[open] .sc-pair article')
        pair.first.wait_for()
        text = pair.all_inner_texts()
        self.record('pair_time_step', len(text) == 2 and '12:00' in text[0] and '12:01' in text[1]
                    and '步骤 1' in text[0] and '步骤 2' in text[1], pairs=len(text))
        close(p)
        return key, row

    def ordinary(self):
        self.mode = 'ordinary'
        p = self.p
        key = 'ordinary'
        self.open(key)
        self.shot(1)
        old = self.show(key)['doc']
        click(p, 'copy-shot')
        guide(p)
        duplicate = self.selected()
        step = self.field(2, 'step').input_value()
        prev = self.field(2, 'previous').input_value()
        click(p, 'undo')
        guide(p)
        restored = self.num() == 4 and self.selected() == 'take' and self.button('save').is_disabled()
        click(p, 'redo')
        guide(p)
        self.record('copy_undo_redo', restored and self.num() == 5 and self.selected() == duplicate and
                    duplicate != 'take' and step == '3' and prev == 'take', step=step, previous=prev,
                    restored=restored, repeatedId=self.selected() == duplicate)
        self.field(2, 'title').fill('转一下封面')
        self.field(2, 'request').fill('晴汐转了一下书封。')
        self.save(2)
        doc = self.show(key)['doc']
        copy = doc['shots'][2]
        parent = old['shots'][1]
        self.record('copy_saved', all(parent[attr] == copy[attr] for attr in ('props','cast','camera','observer'))
                    and doc['shots'][1] == parent and not broken(doc) and self.show(key,1)['doc'] == old,
                    frames=topology(doc), nextPointsTo=doc['shots'][3]['previous'])
        self.shot(3)
        self.field(3, 'previous').select_option(duplicate)
        self.save(3)
        self.shot(2)
        click(p, 'remove-shot')
        close(p)
        self.record('cancel_delete', self.num() == 5 and self.button('save').is_disabled())
        click(p, 'remove-shot')
        submit(p)
        self.loc('#modal[open]').wait_for(state='hidden')
        guide(p)
        now = self.selected()
        click(p, 'undo')
        guide(p)
        restored = self.num() == 5 and self.selected() == duplicate and self.button('save').is_disabled()
        click(p, 'redo')
        guide(p)
        self.save(4)
        after = self.show(key)
        old3 = self.show(key, 3)
        self.record('delete_undo_redo', now == 'offer' and restored and self.num() == 4 and
                    not after['doc']['shots'][2].get('previous') and not broken(after['doc']) and
                    old3['doc']['shots'][3]['previous'] == duplicate, restored=restored,
                    frames=topology(after['doc']), oldLink=old3['doc']['shots'][3]['previous'])
        self.field(2, 'previous').select_option('take')
        self.save(5)
        self.shot(1)
        click(p, 'add-shot')
        self.field(2, 'request').fill('过道尽头的空书车。')
        self.field(2, 'time').fill('16:03')
        self.field(2, 'title').fill('空镜 · 书车')
        self.save(6)
        edited = self.show(key)
        new = edited['doc']['shots'][2]
        self.record('insert_after_take', new['previous'] == 'take' and new['step'] == 3 and not new['cast']
                    and not new['props'] and not broken(edited['doc']), frames=topology(edited['doc']))
        click(p, 'revisions')
        click(p, 'revision', 1)
        self.loc('#sc-saved [data-sc=reload]').wait_for()
        guide(p)
        self.record('old_readonly', self.num() == 4 and self.button('save').is_disabled() and
                    self.show(key,1)['doc'] == old and self.show(key)['doc'] == edited['doc'])
        click(p, 'reload')
        self.loc('#sc-saved [data-sc=reload]').wait_for(state='hidden')
        guide(p)
        self.record('back_to_tip', self.num() == 5 and self.show(key)['rev'] == 6)
        return key, edited

    def locks(self):
        self.mode = 'locks'
        p = self.p
        self.open('locks')
        self.shot(3)
        self.field(3, 'locked').check()
        self.save(2)
        original = self.show('locks')
        last = original['doc']['shots'][3]
        self.record('lock_saved', last['locked'] and '锁定' in self.loc('#sc-frames .on').inner_text())
        can_remove = self.button('remove-shot').is_enabled()
        if can_remove:
            click(p, 'remove-shot')
            if self.loc('#modal[open] button[type=submit]').count():
                submit(p)
                self.loc('#modal[open]').wait_for(state='hidden')
                guide(p)
        deleted = self.num() == 3
        row = self.skip_or_save('locks') if deleted else self.show('locks')
        message = self.message()
        self.record('lock_delete', not can_remove and not deleted and row['doc'] == original['doc']
                    and row['rev'] == 2, allowedDraftRemoval=deleted, deleteDisabled=not can_remove, notice=message)
        if deleted:
            click(p, 'undo')
            guide(p)
        self.loc('#toast.bad:not([hidden])').wait_for(state='hidden')
        self.record('lock_undo', self.num() == 4 and self.button('save').is_disabled() and
                    self.selected() == 'catch')
        self.shot(0)
        rows = []
        for _ in range(2):
            if self.button('copy-shot').is_disabled():
                break
            click(p, 'copy-shot')
            if self.loc('#modal[open]').count():
                close(p)
                break
            guide(p)
            rows.append([self.num(), self.selected(), self.message()])
            if self.selected() == 'reach':
                break
            self.shot(0)
        notice = self.loc('#sc-issues').inner_text()[:160]
        revision = self.skip_or_save('locks')
        errors = broken(revision['doc'])
        old_ids = {s['id'] for s in original['doc']['shots']}
        preserved = [s for s in revision['doc']['shots'] if s['id'] in old_ids] == original['doc']['shots']
        duplicates = [s for s in revision['doc']['shots'] if s['id'] not in old_ids]
        self.record('copies_before_locked_successor', not errors and revision['doc']['shots'][-1] == last
                    and revision['rev'] == 3 and len(duplicates) == 2 and preserved and all(
                        s['step'] == 2 and s['previous'] == 'reach' for s in duplicates)
                    and self.show('locks',2)['doc'] == original['doc'],
                    notices=rows, activeIssue=notice, frames=topology(revision['doc']), violations=errors,
                    revision=revision['rev'], originalFramesUnchanged=preserved)
        if errors:
            self.shot(self.num()-1)
            self.snap('locked-descending-step')
            self.data['checks']['copies_before_locked_successor']['lockedIssue'] = self.loc('#sc-issues').inner_text()
        self.discard()

    def movement(self):
        self.mode = 'movement'
        p = self.p
        self.open('movement')
        self.shot(2)
        base = self.show('movement')
        click(p, 'move-left')
        if self.loc('#modal[open]').count():
            close(p)
        guide(p)
        notice = self.message()
        changed = self.loc('#sc-frames .on').get_attribute('data-key') == '1'
        issue = self.loc('#sc-issues').inner_text()
        if changed:
            click(p, 'undo')
            guide(p)
        self.record('move_left_undo', self.selected() == 'offer' and self.button('save').is_disabled() and
                    self.show('movement')['doc'] == base['doc'], moved=changed, notice=notice, activeIssue=issue)
        self.shot(1)
        click(p, 'move-right')
        if self.loc('#modal[open]').count():
            close(p)
        guide(p)
        notice = self.message()
        current = self.loc('#sc-issues').inner_text()
        if self.button('save').is_enabled():
            self.snap('move-right-active')
        result = self.skip_or_save('movement')
        errors = broken(result['doc'])
        self.record('move_right_disclosure', not errors or '递出' in current+notice or 'offer' in current+notice,
                    activeIssue=current, notice=notice,
                    frames=topology(result['doc']), violations=errors, savedRevision=result['rev'])
        if errors:
            direct = self.button('fix-time').count() == 1
            if direct:
                click(p, 'fix-time')
                guide(p)
            self.record('other_timeline_opens_affected', direct and self.selected() == 'offer',
                        direct=direct, target=self.selected())
            if self.selected() != 'offer':
                self.shot(1)
            issue = self.loc('#sc-issues').inner_text()
            self.snap('move-right-affected')
            self.record('future_reference_on_affected', '前面' in issue or '前序' in issue, affectedIssue=issue)
            self.field(1, 'previous').select_option('reach')
            self.save(result['rev']+1)
            fixed = self.show('movement')
            self.record('relink_recovery', not broken(fixed['doc']) and self.show('movement',1)['doc'] == base['doc'],
                        frames=topology(fixed['doc']), oldHash=hash_value(base['doc']))
        self.discard()

    def locked_move(self):
        self.mode = 'locked_move'
        p = self.p
        self.open('lockedmove')
        self.shot(3)
        self.field(3, 'locked').check()
        self.save(2)
        original = self.show('lockedmove')
        if self.button('move-left').is_enabled():
            click(p, 'move-left')
            if self.loc('#modal[open]').count():
                close(p)
            guide(p)
        notice = self.message()
        result = self.skip_or_save('lockedmove')
        errors = broken(result['doc'])
        self.record('locked_move_preserves_predecessor', not errors and result['rev'] == 2
                    and original['doc'] == result['doc'] and self.button('save').is_disabled(),
                    frames=topology(result['doc']), notice=notice, violations=errors,
                    revision=result['rev'], originalUnchanged=self.show('lockedmove',2)['doc'] == original['doc'])
        if errors:
            self.snap('locked-move')
        self.discard()

    def time_and_branch(self):
        self.mode = 'time_and_branch'
        p = self.p
        self.open('late')
        self.field(0, 'time').fill('19:57')
        self.shot(2)
        self.field(2, 'time').fill('16:03')
        guide(p)
        issue = self.loc('#sc-issues').inner_text()
        click(p, 'sequence')
        self.loc('#toast.bad:not([hidden]),#modal[open]').first.wait_for()
        no_pair = not self.loc('#modal[open] .sc-pair').count()
        message = self.message()
        self.record('lookback_clock_blocked', no_pair and ('时序' in message or '时点' in issue),
                    activeIssue=issue, notice=message)
        if self.loc('#modal[open]').count():
            close(p)
        self.shot(0)
        self.field(0, 'time').fill('16:02')
        self.shot(2)
        click(p, 'sequence')
        self.loc('#modal[open] .sc-pair').wait_for()
        text = self.loc('#modal .sc-pair').inner_text()
        self.record('lookback_clock_valid', '16:02' in text and '16:03' in text and '第 100 天' in text
                    and '所见第 13 天' in text)
        close(p)
        self.save(2)
        self.open('branchbase')
        self.shot(3)
        self.field(3, 'locked').check()
        self.save(2)
        source = self.show('branchbase')
        self.shot(1)
        click(p, 'group', 'props')
        self.field(1, 'props.0.cover').fill('#D34551')
        guide(p)
        click(p, 'branch')
        self.loc('#modal input[name=branch]').fill('autumn')
        submit(p)
        self.loc('#modal input[name=extend]').wait_for()
        warnings = self.loc('#modal .sc-alert').all_inner_texts()
        self.snap('branch-review')
        submit(p)
        self.loc('#modal[open]').wait_for(state='hidden')
        self.loc('#sc-saved [data-sc=revisions]:text-is("r1")').wait_for()
        guide(p)
        key = self.loc('.sc-title').get_attribute('title')
        branch = self.show(key)
        frames = branch['doc']['shots']
        self.record('branch_preserves_lock', key != 'branchbase' and branch['parent']['fromShot'] == 'take'
                    and branch['parent']['rev'] == 2 and branch['doc']['branch'] == 'autumn'
                    and frames[0] == source['doc']['shots'][0] and frames[3] == source['doc']['shots'][3]
                    and all(frames[k]['props'][0]['cover'] == '#D34551' for k in (1,2))
                    and self.show('branchbase')['doc'] == source['doc'] and not broken(branch['doc']),
                    warnings=warnings, frames=topology(branch['doc']), origin=hash_value(source['doc']),
                    branch=hash_value(branch['doc']))
        return key, branch

    def extra_edges(self):
        self.mode = 'extra_edges'
        p = self.p
        # Two normal copy commands generate the same default title. The user
        # must still be able to choose either frame as a predecessor.
        self.open('aliases')
        for _ in range(2):
            self.shot(1)
            click(p, 'copy-shot')
            guide(p)
        self.save(2)
        self.shot(4)
        opts = self.field(4, 'previous').locator('option')
        pairs = [(item.get_attribute('value'), item.text_content()) for item in opts.all()]
        labels = [label for key, label in pairs if key]
        self.record('distinct_predecessor_labels', len(labels) == len(set(labels)),
                    choices=pairs, frame=self.selected())
        copies = [(key, label) for key, label in pairs if key and key not in ('reach','take')]
        if len(copies) == 2 and len(labels) == len(set(labels)):
            selected = []
            for rev, (key, label) in enumerate(copies, 3):
                self.field(4,'previous').select_option(label=label)
                guide(p)
                self.save(rev)
                saved = self.show('aliases')
                selected.append(saved['doc']['shots'][4]['previous'])
            self.record('duplicate_labels_route_to_id', selected == [key for key, label in copies]
                        and not broken(saved['doc']) and self.show('aliases',3)['doc']['shots'][4]['previous']
                        == selected[0], stored=selected)
        else:
            self.record('duplicate_labels_route_to_id', False, stored=[])
        self.open('siblings')
        self.shot(1)
        click(p, 'copy-shot')
        guide(p)
        self.field(2, 'step').fill('2')
        self.field(2, 'previous').select_option('reach')
        self.save(2)
        before = self.show('siblings')
        self.shot(1)
        click(p, 'move-right')
        guide(p)
        self.save(3)
        result = self.show('siblings')
        doc = deepcopy(before['doc'])
        shots = doc['shots']
        shots[1], shots[2] = shots[2], shots[1]
        self.record('move_siblings', result['doc'] == doc and not broken(doc)
                    and self.show('siblings',2)['doc'] == before['doc'], frames=topology(result['doc']))

        self.open('delay')
        self.shot(2)
        self.field(2, 'locked').check()
        self.save(2)
        before = self.show('delay')
        self.shot(1)
        self.field(1, 'time').fill('17:00')
        guide(p)
        active_issue = self.loc('#sc-issues').inner_text()[:160]
        result = self.skip_or_save('delay')
        self.record('locked_clock_dependency', not broken(result['doc']) and result['rev'] == 2
                    and result['doc'] == before['doc'] and '锁定' in active_issue and '递出' in active_issue,
                    frames=topology(result['doc']), violations=broken(result['doc']),
                    activeIssue=active_issue, revision=result['rev'], notice=self.message())
        if self.button('save').is_enabled():
            self.snap('clock-protected')
            click(p, 'undo')
            guide(p)
            self.record('locked_clock_undo', self.field(1,'time').input_value() == '16:03'
                        and self.button('save').is_disabled() and not self.button('fix-time').count())
        self.discard()

        self.open('fraction')
        self.shot(1)
        self.field(1, 'title').fill('临时停顿')
        self.field(1, 'step').fill('2.5')
        field = self.field(1, 'step')
        displayed = field.input_value()
        invalid = field.evaluate('el => !el.validity.valid')
        attempts = []
        def watch_save(req):
            if req.url == self.app.url + '/api/scene/save':
                attempts.append(True)
        p.on('request', watch_save)
        p.keyboard.press('Control+s')
        # An intentional bad integer may be stopped before any request. Let
        # Chrome finish native validation and read the actual stored revision.
        p.wait_for_timeout(540)
        result = self.show('fraction')
        p.remove_listener('request', watch_save)
        self.record('bad_step_does_not_commit', not attempts and result['rev'] == 1 and invalid
                    and displayed == '2.5', requests=len(attempts), typed=displayed, invalid=invalid,
                    revision=result['rev'], notice=self.message(),
                    savedStep=result['doc']['shots'][1]['step'], savedTitle=result['doc']['shots'][1]['title'])
        if result['rev'] > 1:
            self.snap('invalid-step-saved')
        else:
            field.fill('3')
            self.save(2)
            saved = self.show('fraction')['doc']['shots'][1]
            self.record('corrected_step_commits', saved['step'] == 3 and saved['title'] == '临时停顿')

    def cli_locks(self, folder):
        """Local CLI persistence checks. No real permissions, provider or draw calls."""
        self.mode = 'cli_locks'
        cli = self.app.cli
        for case in ('reorder', 'later_clock', 'later_day', 'later_step'):
            key = 'cli-' + case.replace('_', '-')
            first = cli('scene','new','--sample','library','--id',key)
            baseline = cli('scene','edit',key,'--expect',1,'--set','shots.3.locked=true')
            edited = deepcopy(baseline['doc'])
            frames = edited['shots']
            if case == 'reorder':
                frames[2], frames[3] = frames[3], frames[2]
                fixture = folder / 'later-order.json'
                with fixture.open('x', encoding='utf-8') as f:
                    json.dump(edited, f, ensure_ascii=False)
                change = ['--file',fixture]
            else:
                field, value = {'later_clock':('time','17:00'), 'later_day':('day',14),
                                'later_step':('step',7)}[case]
                frames[2][field] = value
                change = ['--set',f'shots.2.{field}={value}']
            require(broken(edited), 'negative fixture did not change timeline')
            rejection = None
            previous_call = len(self.app.calls)
            try:
                rejection = cli('scene','edit',key,'--expect',2,*change,error='scene_locked')
            except AssertionError:
                if len(self.app.calls) == previous_call:
                    raise
            outcome = self.app.calls[-1]
            saved = self.show(key)
            held = saved['doc'] == baseline['doc'] and saved['rev'] == 2 and saved['history'] == baseline['history']
            self.record('cli_lock_' + case, rejection is not None and held and
                        self.show(key,1)['doc'] == first['doc'], error=outcome['error'], code=outcome['code'],
                        revision=saved['rev'], immutable=held, attempted=broken(edited), after=broken(saved['doc']))
        key = 'cli-review'
        cli('scene','new','--sample','library','--id',key)
        original = cli('scene','edit',key,'--expect',1,'--set','shots.3.locked=true')
        moved = cli('scene','edit',key,'--expect',2,'--set','shots.2.time=16:05')
        self.record('cli_lock_valid_time', moved['rev'] == 3 and not broken(moved['doc'])
                    and moved['doc']['shots'][3] == original['doc']['shots'][3]
                    and moved['doc']['shots'][2]['time'] == '16:05')
        def eligibility(project):
            state = cli('scene','compile',project,'--shot','catch')
            require(state['ready'], 'permission checked on an unready synthetic shot')
            return state['externalAllowed']
        local = eligibility(key)
        reviewed = cli('scene','edit',key,'--expect',3,'--set','distribution=reviewed')
        marked = eligibility(key)
        fork = cli('scene','copy',key,'--expect',4,'--new-id','cli-fork','--from-shot','offer','--branch','mono')
        fork_mark = eligibility('cli-fork')
        revoked = cli('scene','edit',key,'--expect',4,'--set','distribution=local_only')
        withdrawn = eligibility(key)
        self.record('cli_lock_review_and_withdraw', [local, marked, fork_mark, withdrawn] == [False,True,False,False]
                    and revoked['rev'] == 5 and reviewed['rev'] == 4 and revoked['doc'] == moved['doc']
                    and fork['doc']['distribution'] == 'local_only'
                    and self.show(key,4)['doc'] == reviewed['doc']
                    and all(row['doc']['shots'] == moved['doc']['shots'] for row in (reviewed, fork, revoked)),
                    local=local, marked=marked, fork=fork_mark, withdrawn=withdrawn,
                    revisions=[moved['rev'],reviewed['rev'],revoked['rev']])
        return key, revoked

    def prior_ui(self):
        self.mode = 'prior_ui'
        p = self.p
        self.open('raised')
        click(p, 'group', 'place')
        self.loc('[data-path="place.floor"]').fill('25')
        guide(p)
        text = self.loc('#sc-metrics').inner_text()
        self.record('floor_display', '110 cm' in text and '51 cm' in text and '45 cm' in text, metrics=text)
        self.save(2)
        self.open('reader')
        click(p, 'group', 'people')
        click(p, 'entity-id', 'people.1')
        self.loc('#modal input[name=id]').fill('reader-two')
        submit(p)
        self.loc('#modal[open]').wait_for(state='hidden')
        self.save(2)
        frame = self.show('reader')['doc']['shots'][0]
        prop = frame['props'][0]
        facts = [f['value'] for f in frame['facts'] if f['property'] in ('held_by', 'location')]
        self.record('renamed_location', prop['holder'] == prop['location'] == 'reader-two'
                    and facts == ['reader-two','reader-two'], fields=[prop['holder'],prop['location'], *facts])

    def guarded_inputs(self):
        self.mode = 'guarded_inputs'
        p = self.p
        for attr in ('locked','previous'):
            key = 'guard-' + attr
            self.open(key)
            self.shot(1)
            self.field(1,'step').fill('2.5')
            control = self.field(1,attr)
            first = control.is_checked() if attr == 'locked' else (control.input_value() or None)
            if control.is_enabled():
                if attr == 'locked':
                    control.click()
                else:
                    control.select_option('')
            preserved = self.field(1,'step').input_value() == '2.5'
            self.field(1,'step').fill('3')
            guide(p)
            shown = control.is_checked() if attr == 'locked' else (control.input_value() or None)
            self.snap('corrected-visible-' + attr)
            self.save(2, ctrl=True)
            saved = self.show(key)['doc']['shots'][1]
            self.record('corrected_' + attr + '_matches_control', saved.get(attr) == shown == first and
                        saved['step'] == 3 and preserved and control.is_enabled(), previous=first,
                        invalidTextKept=preserved, displayed=shown, stored=saved.get(attr), step=saved['step'])
            if saved.get(attr) != shown:
                self.snap('corrected-committed-' + attr)

    def protected_parent(self):
        self.mode = 'protected_parent'
        p = self.p
        key = 'dependent'
        self.open(key)
        self.shot(3)
        self.field(3,'locked').check()
        self.save(2)
        original = self.show(key)
        self.shot(2)
        if self.button('move-right').is_enabled():
            click(p,'move-right')
            guide(p)
        self.record('locked_dependency_move_right', self.selected() == 'offer' and
                    self.button('save').is_disabled() and self.num() == 4, notice=self.message())
        if self.button('save').is_enabled():
            click(p,'undo')
            guide(p)
        warning = ''
        if self.button('remove-shot').is_enabled():
            click(p,'remove-shot')
            if self.loc('#modal[open] button[type=submit]').count():
                warning = self.loc('#modal[open]').inner_text()[:135]
                submit(p)
                self.loc('#modal[open]').wait_for(state='hidden')
                guide(p)
        draft_removed = self.num() < 4
        linked_after = self.field(2,'previous').input_value() if draft_removed else 'offer'
        result = self.skip_or_save(key)
        self.record('locked_dependency_delete', original['doc'] == result['doc'] and result['rev'] == 2
                    and not draft_removed and self.button('save').is_disabled() and
                    (self.button('remove-shot').is_disabled() or '接住' in self.message()),
                    changedDraft=draft_removed, lockedDraftLink=linked_after, warning=warning, notice=self.message())
        self.snap('protected-predecessor')
        if draft_removed:
            click(p,'undo')
            guide(p)
        self.shot(3)
        self.record('locked_dependency_delete_undo', self.num() == 4 and
                    self.field(3,'previous').input_value() == 'offer' and self.field(3,'locked').is_checked()
                    and self.button('save').is_disabled())
        self.field(3,'locked').uncheck()
        self.save(3)
        self.shot(2)
        click(p,'remove-shot')
        submit(p)
        self.loc('#modal[open]').wait_for(state='hidden')
        guide(p)
        self.save(4)
        row = self.show(key)
        self.record('unlocked_dependency_delete', self.num() == 3 and self.selected() == 'catch'
                    and not row['doc']['shots'][2].get('previous') and not broken(row['doc'])
                    and self.show(key,2)['doc'] == original['doc'], frames=topology(row['doc']))

    def midnight(self):
        self.mode = 'midnight'
        p = self.p
        key = 'midnight'
        self.open(key)
        self.shot(1)
        click(p,'add-shot')
        new = self.selected()
        self.field(2,'title').fill('闭馆前')
        self.field(2,'request').fill('空镜，闭馆前的灯光。')
        self.field(2,'time').fill('23:59')
        self.shot(3)
        self.field(3,'previous').select_option(new)
        guide(p)
        self.save(3)
        before = self.show(key)
        frames = before['doc']['shots']
        self.record('midnight_insert', frames[2]['previous'] == 'take' and frames[3]['previous'] == new
                    and [f['day'] for f in frames] == [13,13,13,14,14] and not broken(before['doc']),
                    frames=topology(before['doc']), days=[f['day'] for f in frames])
        self.shot(2)
        self.field(2,'day').fill('14')
        guide(p)
        issue = self.loc('#sc-issues').inner_text()
        click(p,'undo')
        guide(p)
        clean = self.field(2,'day').input_value() == '13' and self.button('save').is_disabled()
        click(p,'redo')
        guide(p)
        self.record('midnight_undo_redo', '递出' in issue and clean and self.field(2,'day').input_value() == '14'
                    and self.button('fix-time').count() == 1, returnedToClean=clean, issue=issue)
        self.field(2,'time').fill('00:00')
        guide(p)
        self.save(4,ctrl=True)
        after = self.show(key)
        self.record('midnight_saved', not broken(after['doc']) and self.show(key,3)['doc'] == before['doc']
                    and after['doc']['shots'][2]['time'] == '00:00' and not self.button('fix-time').count(),
                    frames=topology(after['doc']), days=[f['day'] for f in after['doc']['shots']])
        return key, after

def run(folder, report, out):
    app = App(folder, PORT)
    app.env.update(TMP=str(folder), TEMP=str(folder), NO_PROXY='127.0.0.1',
                   USERPROFILE=str(folder), APPDATA=str(folder / 'roaming'), LOCALAPPDATA=str(folder / 'local'))
    require(not app.home.exists(), 'workspace already exists')
    report['calls'] = app.calls
    report['services'] = []
    expected = []
    for turn, size in enumerate(((1366,768), (1600,920))):
        port_free(PORT)
        app.start()
        stamp = dict(port=app.port, pid=app.pid, created=instance_start(app.pid), stopped=False)
        report['services'].append(stamp)
        check_owner(app, folder, stamp)
        stamp.update(authenticated=True, ownedDatabase=True)
        walk = None
        try:
            if turn == 0:
                report['before'] = counts(app, folder)
                require(report['before']['scene_projects'] == report['before']['external_actions'] == 0,
                        'unexpected nonempty fixture')
                for key in ('ordinary','locks','movement','lockedmove','branchbase','late','raised',
                            'aliases','siblings','delay','fraction','guard-locked','guard-previous',
                            'dependent','midnight'):
                    source = {'late':'bookmark','raised':'roof'}.get(key, 'library')
                    app.cli('scene','new','--sample',source,'--id',key)
                app.cli('scene','import','--file',V/'world-kit'/'snapshots'/'02-take.json','--id','reader')
                app.cli('scene','edit','midnight','--expect',1,'--set','shots.2.day=14',
                        '--set','shots.3.day=14','--set','shots.2.time=00:07','--set','shots.3.time=00:10')
            with browser(app, folder / ('browser-' + str(turn)), report, None, *size) as page:
                walk = Walk(app, page, report, out)
                if turn == 0:
                    walk.guarded_inputs()
                    walk.protected_parent()
                    click(page,'home')
                    expected.append(walk.new_blank())
                    expected.append(walk.ordinary())
                    walk.locks()
                    walk.movement()
                    walk.locked_move()
                    expected.append(walk.time_and_branch())
                    walk.prior_ui()
                    walk.extra_edges()
                    expected.append(walk.cli_locks(folder))
                    expected.append(walk.midnight())
                else:
                    for number, (key, old) in enumerate(expected):
                        walk.open(key)
                        row = walk.show(key)
                        walk.record('reopen_' + str(number), row['doc'] == old['doc'] and row['rev'] == old['rev']
                                    and walk.num() == len(old['doc']['shots']) and not broken(row['doc']),
                                    revision=row['rev'], frames=topology(row['doc']), digest=hash_value(row['doc']))
                    walk.open(expected[2][0])
                    walk.shot(3)
                    walk.record('branch_locked_after_restart', walk.field(3,'locked').is_checked())
                session = report['sessions'][-1]
                walk.record('browser_' + str(turn), not session['errors'] and not session['denied'] and
                            all(route == '/api/scene/save' and status == 409 for route,status in session['http']))
            report['after'] = counts(app, folder)
            require(report['after']['external_actions'] == 0 and
                    report['after']['runs'] == report['before']['runs'], 'unexpected drawing or external action')
        except Exception:
            report['phase'] = walk.mode if walk else 'launch'
            raise
        finally:
            check_owner(app, folder, stamp)
            app.stop()
            stop = time.monotonic() + 8
            while time.monotonic() < stop and instance_start(stamp['pid']) == stamp['created']:
                time.sleep(.08)
            require(instance_start(stamp['pid']) is None and not (app.home/'instance.json').exists(), 'still active')
            port_free(PORT)
            stamp.update(stopped=True, portFree=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--snapshot', action='store_true')
    ap.add_argument('--evidence', type=Path)
    args = ap.parse_args()
    configure(args.snapshot)
    base = Path(os.environ['TMP'])
    require(base == Path(os.environ['TEMP']) and base.resolve(strict=True) == base and
            base.drive.lower() == 'd:' and base.name == 'timeline' and
            base.parent.parent == PRODUCT.parents[1] / '.local', 'require dedicated D: timeline scratch')
    require(Path(tempfile.gettempdir()).resolve() == base, 'temp fallback outside test directory')
    out = args.evidence
    if out:
        require(out.is_absolute() and out.resolve() == out and out.parent.name == 'timeline-ui'
                and out.parent.parent.name == 'independent', 'choose new child of independent/timeline-ui')
        out.mkdir(exist_ok=False)
    report = dict(version=version(), script=fingerprint(HERE), checks={}, passed=False, port=PORT,
                  isolation='own P07 temporary workspace, Chromium profiles, numeric loopback only',
                  scope='synthetic scene editing, no model or drawing, independent CLI and persisted revision checks')
    folder = Path(tempfile.mkdtemp(prefix='timeline-ui-', dir=base))
    require(folder.parent == base and folder.resolve() == folder, 'scratch escaped ownership boundary')
    try:
        run(folder, report, out)
        report['failed'] = [k for k,v in report['checks'].items() if not v['ok']]
        report['passed'] = not report['failed']
    except Exception as err:
        report['exception'] = type(err).__name__
        raise
    finally:
        reports = report.get('services', [])
        report['stopped'] = bool(reports) and all(x['stopped'] for x in reports)
        if (report['stopped'] and folder.resolve() == folder and folder.parent == base and
                folder.name.startswith('timeline-ui-') and not list(folder.glob('atelier-test-*/instance.json'))):
            shutil.rmtree(folder)
        report['scratchRemoved'] = not folder.exists()
        report['sourceUnchanged'] = version() == report['version']
        report['passed'] &= report['scratchRemoved'] and report['sourceUnchanged']
        if out:
            with (out / 'records.json').open('x', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
                f.write('\n')
        print('failed', report.get('failed', []), 'stopped', report['stopped'],
              'scratchRemoved', report['scratchRemoved'], flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
