import sqlite3
from contextlib import closing

from tests.test_evidence import client, paper
from tests.test_library_merge import pair


def test_save_reopen_update_and_restore_ordered_comparison_and_template(tmp_path):
    with client(tmp_path) as c:
        pids = [paper(c, title)['id'] for title in ['Alpha', 'Beta']]
    with closing(sqlite3.connect(tmp_path/'library.sqlite3')) as db:
        db.execute('DROP TABLE IF EXISTS comparison_papers')
        db.execute('DROP TABLE IF EXISTS comparisons')
        db.execute('PRAGMA user_version=5')
        db.commit()
    with client(tmp_path) as c:
        url = '/api/comparisons'
        args = {'name': 'MZI mesh', 'ids': pids, 'metrics': ['串扰', '插入损耗'], 'method': '仿真'}
        group = c.post(url, json=args).raise_for_status().json()
        assert group['ids'] == pids and group['metrics'] == args['metrics']
        assert c.post(url, json={**args, 'name': '  MZI MESH '}).status_code == 409
        template = c.post(url, json={'name': '模板', 'metrics': ['功耗'], 'template': True}).raise_for_status().json()
        assert template['ids'] == [] and template['template']
        for delta in ({'template': True}, {'ids': []}, {'ids': ['stale']}, {'metrics': ['a', 'a']}, {'metrics': []}):
            assert c.post(url, json={**args, 'name': 'other', **delta}).is_error
        key = url+'/'+group['id']
        changes = {'name': 'MZI 定稿', 'metrics': ['损耗', '功耗'], 'method': '实验', 'rev': 1}
        updated = c.patch(key, json=changes).raise_for_status().json()
        assert updated['rev'] == 2 and updated['ids'] == pids and updated['method'] == '实验'
        assert c.patch(key, json=changes).status_code == c.delete(key+'?rev=1').status_code == 409
        c.delete('/api/papers/'+pids[0]).raise_for_status()
        current = next(p for p in c.get(url).json() if not p['template'])
        assert current['ids'] == pids[1:] and current['missing'] == 1
        c.post('/api/trash/'+pids[0]+'/restore').raise_for_status()
        saved = c.get(url).raise_for_status().json()
        assert updated in saved and template in saved
        home = tmp_path/'copy'
        home.mkdir()
        (home/'library.sqlite3').write_bytes(c.get('/api/backup').raise_for_status().content)
    with client(home) as c:
        assert c.get(url).json() == saved
        c.delete(key+'?rev=2').raise_for_status()
        assert c.get(url).json() == [template]
        assert len(c.get('/api/papers').json()) == 2
    copy, = tmp_path.glob('pre-migration-v5-*.sqlite3')
    with closing(sqlite3.connect(copy)) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 5


def test_saved_rows_follow_merge_and_split_again(tmp_path):
    with client(tmp_path) as c:
        a, b, args = pair(c)
        path = '/api/comparisons'
        ids = [b['id'], a['id']]
        c.post(path, json={'name': 'Example', 'ids': ids, 'metrics': ['压降']}).raise_for_status()
        c.post('/api/merge', json=args).raise_for_status()
        assert c.get(path).json()[0]['ids'] == [a['id']]
        c.post('/api/merge/'+b['id']+'/undo').raise_for_status()
        assert c.get(path).json()[0]['ids'] == ids
