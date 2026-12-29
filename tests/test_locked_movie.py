"""Stage 21A. Run with CANDIDATE/Oryn.app NEW_SCRATCH_DIR. Only the writer is simulated."""
import hashlib
import json
from pathlib import Path
import plistlib
import sqlite3
import subprocess as sp
import sys
import wave


# Both drafts violate the lock. A unique first-draft marker proves that the
# engine actually used the retry before repairing the second draft locally.
WRITER = r'''#!/usr/bin/python3 -IB
import json, sys
from pathlib import Path
base = Path(__file__).resolve().parents[1]
model = sys.argv[sys.argv.index('--model') + 1]
assert model in ('ch_default', 'ch_test')
case = base / model
prompt = sys.stdin.read()
n = len(list(case.glob('prompt-*.txt'))) + 1
(case / ('prompt-%d.txt' % n)).write_text(prompt)
assert n <= 2
reply = json.loads((case / 'reply.json').read_bytes())
if n == 1:
    reply['shots'][0]['line'] = '试写残句' + reply['shots'][0]['line']
print(json.dumps(dict(type='text', part=dict(text=json.dumps(reply, ensure_ascii=False)))))
'''

TITLE = '怎样让热量更快散开？'
CASES = [
    ('ch_default', '芯片实验室', 'tpl_chip', '芯片散热版', '做热设计的工程师', '每镜给一个工程判断',
     '从芯片看散热。', '记得检查风道。', ['众所周知', '家人们'],
     ['芯片工作会发热。', '热量传到散热片。', '薄片增大散热面积。', '风扇带走热量。']),
    ('ch_test', '厨房观察', 'tpl_soup', '热汤观察版', '喜欢做对照的厨师', '每句描述一个厨房动作',
     '从一碗汤说起。', '入口前先试温。', ['总而言之', '绝对神奇'],
     ['热汤倒进浅盘。', '液面接触空气。', '水分蒸发带走热量。', '搅拌能加快冷却。']),
]


def profile(case, tracks):
    channel, name, key, label, persona, rhythm, opening, closing, forbidden, lines = case
    blocks = [
        dict(id=key + '_b' + str(i), name=label + part, pattern=pattern, mustHave=line[:-1],
             preferredTrack=track, shots=1, enabled=True)
        for i, (part, pattern, line, track) in enumerate(zip(
            ['起点', '路径', '机制', '收束'], ['指出对象', '解释去向', '呈现变化', '给出操作'], lines, tracks), 1)
    ]
    template = dict(id=key, name=label, origin='custom', locked=True, referenceSeconds=12,
                    persona=persona, rhythm=rhythm, fixedOpening=opening, fixedClosing=closing,
                    forbiddenWords=forbidden, outline=' → '.join(b['name'] for b in blocks), blocks=blocks)
    settings = dict(world='apple_white_lab', styleId='builtin:apple_white_lab', aspect='16:9',
                    tts='local', voice='Tingting', elevenVoice='', rate=230, presenter='',
                    engine='opencode', model=channel, motionEngine='local', motionModel='',
                    videoModel='', imageModel='', feedbackMode='off', topicOrder='fifo')
    return dict(id=channel, name=name, settings=settings, activeTemplateId=key, templates=[template])


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def verify_prompts(folder, template, other):
    paths = sorted(folder.glob('prompt-*.txt'))
    assert len(paths) == 2, ('expected exactly one writing retry', paths)
    first, second = [p.read_text() for p in paths]
    terms = template['forbiddenWords']
    assert all(term in first and second.count(term) > first.count(term) for term in terms), 'retry missing hits'
    for prompt in (first, second):
        assert all(template[k] in prompt for k in ('persona', 'rhythm', 'fixedOpening', 'fixedClosing'))
        assert other['persona'] not in prompt and other['fixedOpening'] not in prompt
        # Inspect the structured rules, not block names repeated in the outline.
        for offset, char in enumerate(prompt):
            if char != '{':
                continue
            try:
                rules, _ = json.JSONDecoder().raw_decode(prompt[offset:])
            except ValueError:
                continue
            if 'blocks' in rules:
                break
        else:
            raise AssertionError('missing structured block instruction')
        assert rules['locked'] is True and rules['forbiddenWords'] == terms
        keys = ('id', 'name', 'pattern', 'mustHave', 'preferredTrack', 'shots')
        assert [[b[k] for k in keys] for b in rules['blocks']] == [[b[k] for k in keys] for b in template['blocks']]


def verify_movie(app, env, root, film, channel, body, other):
    template = channel['templates'][0]
    movie = Path(film['path'])
    assert movie.resolve() == root / 'Films' / film['id'] / 'film.mp4' and root in movie.resolve().parents
    plan = json.loads((movie.parent / 'clock.json').read_bytes())
    for row in (film, plan):
        assert (row['channelId'], row['copyId']) == (channel['id'], template['id'])
    shots = plan['shots']
    lines = [s['line'] for s in shots]
    spoken = ''.join(lines)
    assert len(lines) == film['total'] == 4 and all(l.strip() for l in lines)
    for field, at_edge in [('fixedOpening', lines[0].startswith), ('fixedClosing', lines[-1].endswith)]:
        assert at_edge(template[field]) and spoken.count(template[field]) == 1
        assert other[field] not in spoken
    assert all(word not in spoken for word in template['forbiddenWords'] + ['试写残句'])
    assert all(expected in line for expected, line in zip(body, lines)), lines
    tracks = [b['preferredTrack'] for b in template['blocks']]
    assert [(s['blockId'], s['blockName']) for s in shots] == [(b['id'], b['name']) for b in template['blocks']]
    assert [s['track'] for s in shots] == [s['mode'] for s in shots] == tracks
    assert film['state'] == 'awaiting_human' and film['fallback'] == 0
    assert plan['voice'] == 'Tingting' and plan['rate'] == 48000
    with wave.open(str(movie.parent / 'master.wav'), 'rb') as master:
        assert (master.getnchannels(), master.getframerate(), master.getnframes()) == (1, 48000, plan['samples'])
    physical = plan['physical']
    assert physical['frames'] == sum(s['frames'] for s in shots) == plan['frames']
    assert physical['resolution'] == '1920x1080' and physical['fps'] == 60
    assert physical['audioSeconds'] > 0 and physical['moving'] > 0
    sp.run([app / 'Contents/Helpers/ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', movie,
            '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-'], cwd=root, env=env, check=True, timeout=90)
    return dict(channelId=channel['id'], copyId=template['id'], id=film['id'], state=film['state'],
                lines=lines, tracks=tracks, blocks=[s['blockId'] for s in shots],
                forbiddenHits=0, writerCalls=2, fullDecode=True,
                file=str(movie.relative_to(root)), sha256=hashlib.sha256(movie.read_bytes()).hexdigest(), **physical)


def main(app, out):
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    for p in (app, out):
        assert not {'applications', 'hourglass studio', 'oryn preview', 'application support'} & {
            part.casefold() for part in p.parts}
    assert app.name == 'Oryn.app' and app not in out.parents
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    build = int(info['CFBundleVersion'])
    assert build >= 139 and info['CFBundleIdentifier'] == 'studio.oryn.channel.preview.b' + str(build)
    out.mkdir(parents=True, mode=0o700)
    home, root, tools = out / 'home', out / 'workspace', out / 'bin'
    for path in home, root, tools:
        path.mkdir(mode=0o700)
    stub = tools / 'opencode'
    stub.write_text(WRITER)
    stub.chmod(0o700)
    env = dict(HOME=str(home), CFFIXED_USER_HOME=str(home), TMPDIR=str(home) + '/', LANG='en_US.UTF-8',
               ORYN_ISOLATED_PATH='1', ORYN_WORKSPACE=str(root), PATH=str(tools) + ':/usr/bin:/bin:/usr/sbin:/sbin')

    def run(**request):
        result = sp.run([app / 'Contents/MacOS/Oryn', '--job', root], input=json.dumps(request) + '\n',
                        cwd=home, env=env, timeout=240, check=True, capture_output=True, text=True)
        reply = json.loads(result.stdout)
        assert reply['ok'], reply
        return reply['value']

    channels = [profile(CASES[0], ['card', 'code', 'card', 'code']),
                profile(CASES[1], ['code', 'card', 'code', 'card'])]
    records = []
    for i, channel in enumerate(channels):
        folder = out / channel['id']
        folder.mkdir()
        template = channel['templates'][0]
        other = channels[1 - i]['templates'][0]
        body = CASES[i][-1]
        bad = [dict(title=b['name'], line=template['forbiddenWords'][j % 2] + line,
                    visual=b['mustHave'], track='card') for j, (line, b) in enumerate(zip(body, template['blocks']))]
        # First channel omits block IDs. The second supplies all four out of order.
        if i:
            for shot, block in zip(bad, template['blocks']):
                shot['blockId'] = block['id']
            bad.reverse()
        write_json(folder / 'reply.json', dict(title=TITLE, shots=bad))
        store = root / 'ChannelRecipes.json'
        write_json(store, dict(schema=2, activeChannelId=channel['id'], channels=channels))
        before = store.read_bytes()
        recipe = dict(channel['settings'], channelId=channel['id'], channel=channel['name'],
                      copyId=template['id'], copyTemplate=template, seconds=template['referenceSeconds'])
        request = dict(op='batch', count=1, topics=[dict(title=TITLE, summary=''.join(body))], recipe=recipe)
        batch = run(**request)
        assert batch['complete'] == 1 and not batch['skipped'] and len(batch['films']) == 1, batch
        film = batch['films'][0]
        verify_prompts(folder, template, other)
        records.append(verify_movie(app, env, root, film, channel, body, other))
        repeat = run(**request)
        assert repeat['alreadyMade'] == 1 and repeat['complete'] == 0 and not repeat['skipped'], repeat
        assert len(list(folder.glob('prompt-*.txt'))) == 2 and before == store.read_bytes()
        print('PASS', channel['id'], template['id'], '4 blocks, 1 retry, fixed edges, no forbidden words,',
              'full A/V decode, same-channel duplicate skipped', flush=True)

    dbfile = root / 'VidMuse/Production/control/jobs.sqlite3'
    with sqlite3.connect(dbfile.as_uri() + '?mode=ro', uri=True) as db:
        assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [('films',)]
        rows = [json.loads(row[0]) for row in db.execute('SELECT summary FROM films')]
    keys = ('id', 'channelId', 'copyId', 'state')
    assert len(rows) == len({r['id'] for r in rows}) == 2 and {r['title'] for r in rows} == {TITLE}
    assert {tuple(r[k] for k in keys) for r in rows} == {tuple(r[k] for k in keys) for r in records}
    write_json(out / 'results.json', dict(build=build, sameTitleAcrossChannels=True, sqliteRows=len(rows),
                                         fullDecode=len(records), films=records))
    print('PASS two independent channels, same title, two awaiting_human films', flush=True)


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
