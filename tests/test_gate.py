"""The approval gate (task 1764): Layer 2's tool-call check, his yes from the chat, the hook's
output, and the hub's approval endpoint."""
import io
import json
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT, LiveHub  # noqa: E402
import gate  # noqa: E402

T = gate.rules
TMP = os.sep + 'tmp'  # scratch, as the gate reads it
CLIENT = os.path.join(ROOT, 'client', 'tasks')


def bash(cmd, cwd='/root/projects/shop'):
    return T.risky_call('Bash', {'command': cmd}, cwd)


def transcript(*turns, at=None):
    """A transcript file from (origin, text) turns; origin None leaves turnOrigin out, 'agent' is what the
    agent said. Turns are stamped a minute ago unless `at` (ISO) says when."""
    f = tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False)
    stamp = at or time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 60))
    for origin, text in turns:
        if origin == 'agent':
            f.write(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}) + '\n')
            continue
        rec = {'type': 'user', 'message': {'role': 'user', 'content': text}, 'timestamp': stamp}
        if origin == 'compact':
            rec.update(turnOrigin='human', isCompactSummary=True)
        elif origin == 'tool':
            rec['message']['content'] = [{'type': 'tool_result', 'content': text}]
        elif origin:
            rec['turnOrigin'] = origin
        f.write(json.dumps(rec) + '\n')
        f.write(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'ok'}]}}) + '\n')
    f.close()
    return f.name


class RiskyCallTest(unittest.TestCase):
    def test_risky_commands_name_their_category(self):
        for cmd, cat in (
                ('vercel --prod', 'live'), ('vercel deploy --prod --yes', 'live'), ('npm publish', 'publish'),
                ('gh release create v1.0', 'publish'), ('git push --force origin main', 'delete'),
                ('git push origin --delete main', 'delete'), ('rm -rf ~/projects/shop', 'delete'),
                ('sudo rm -r /root/projects/ledger/data', 'delete'), ('sqlite3 data/usage.db "DROP TABLE tasks"', 'delete'),
                ('psql -c "delete from users"', 'delete'),
                ('python3 -c "import smtplib; smtplib.SMTP(\'smtp.gmail.com\').sendmail(a, b, m)"', 'send'),
                ("ssh cloud 'cd /srv/client && vercel --prod'", 'live'), ('bash -c "npm publish"', 'publish'),
                ("python3 - <<'EOF'\nimport smtplib\nsmtplib.SMTP_SSL('smtp.mail.me.com').send_message(m)\nEOF", 'send'),
                ("psql $DB <<'SQL'\nDROP TABLE users;\nSQL", 'delete'), ('FOO=1 npx vercel --prod', 'live'),
                ('curl -X POST https://api.resend.com/emails -d @m.json', 'send'), ('echo hi | mail -s Hi x@y.cz', 'send'),
                ("osascript -e 'tell application \"Mail\" to send m'", 'send'), ('gh issue create -R vercel/next.js -t x',
                'people'),
                ('gh pr comment 3 -R someone/repo -b hi', 'people'), ('gh repo delete example-user/x --yes', 'delete'),
                ('stripe refunds create --charge ch_1', 'pay'), ('fly deploy', 'live'), ('eas submit -p ios', 'publish')):
            hit = bash(cmd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], cat, cmd)

    def test_ordinary_work_passes(self):
        for cmd in ('ls -la', 'git push -u origin feat/x', 'git push origin main', 'rm -rf node_modules dist .next',
                    'rm -rf /tmp/build-123', 'rm -f notes.txt', 'gh pr create -R example-user/shop -t x',
                    'gh pr merge 5 --squash', 'cd ~/projects/lighthouse && vercel --prod', 'vercel deploy',
                    'grep -rn "send" .', 'echo "DROP TABLE" > notes.md && cat notes.md | head',
                    'python3 -m unittest', 'git push origin --delete feat/old-branch', 'find /tmp/x -name "*.log" -delete'):
            self.assertIsNone(bash(cmd, '/root/projects/site'), cmd)
        self.assertIsNone(bash('grep -rn "send" .'))

    def test_words_that_only_carry_text_never_act(self):
        for cmd in ('tasks note 12 "deploy with vercel --prod tomorrow, then npm publish"',
                    'git commit -qm "fix: never git push --force; drop table guard"',
                    'echo "rm -rf ~/projects/x" >> notes.md', 'grep -n "DELETE FROM task_sessions" hub/*.py',
                    "cat > deploy.sh <<'EOF'\nvercel --prod\nnpm publish\nEOF",
                    'gh pr create -R example-user/x --title "npm publish flow" --body "runs vercel --prod"',
                    'gh pr merge 392 --squash --delete-branch', 'rm -rf $d', 'rm -rf /root/agent-work/task-5-1',
                    "python3 - <<'EOF'\nprint('smtplib and stripe are words here')\nEOF"):
            self.assertIsNone(bash(cmd), cmd)
        self.assertIsNone(T.risky_call('Bash', {'command': 'rm -r gt'}, '/tmp'))
        self.assertIsNone(T.risky_call('mcp__claude-code-remote__send_message', {'message': 'hi'}))

    def test_a_script_that_sends_is_caught_by_its_contents(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'blast.py'), 'w') as f:
                f.write('import smtplib\nsmtplib.SMTP("smtp.gmail.com").sendmail(a, b, m)\n')
            with open(os.path.join(d, 'ok.py'), 'w') as f:
                f.write('print("hi")\n')
            self.assertEqual(T.risky_call('Bash', {'command': 'python3 blast.py'}, d)[0], 'send')
            self.assertIsNone(T.risky_call('Bash', {'command': 'python3 ok.py'}, d))

    def test_mcp_tools(self):
        self.assertEqual(T.risky_call('mcp__claude_ai_Gmail__send_message', {})[0], 'send')
        self.assertIsNone(T.risky_call('mcp__claude_ai_Gmail__create_draft', {}))
        self.assertIsNone(T.risky_call('mcp__claude_ai_Gmail__delete_draft', {}))
        for tool in ('mcp__Read_and_Send_iMessages__send_imessage', 'mcp__discord__send_channel_message',
                     'mcp__whatsapp__send_whatsapp', 'mcp__slack__reply_to_thread', 'mcp__github__create_comment'):
            self.assertEqual(T.risky_call(tool, {})[0], 'send', tool)
        for tool in ('mcp__Read_and_Send_iMessages__read_imessages', 'mcp__figma__get_comments',
                     'mcp__Read_and_Send_iMessages__search_contacts'):
            self.assertIsNone(T.risky_call(tool, {}), tool)
        self.assertEqual(T.risky_call('mcp__claude_ai_Gmail__trash_thread', {})[0], 'delete')
        self.assertEqual(T.risky_call('mcp__claude_ai_Supabase__execute_sql', {'query': 'DROP TABLE x'})[0], 'delete')
        self.assertIsNone(T.risky_call('mcp__claude_ai_Supabase__execute_sql', {'query': 'select 1'}))
        self.assertEqual(T.risky_call('mcp__claude_ai_Google_Calendar__create_event', {'attendees': ['a@b.cz']})[0], 'people')
        self.assertIsNone(T.risky_call('mcp__claude_ai_Google_Calendar__create_event', {'summary': 'gym'}))
        self.assertIsNone(T.risky_call('Read', {'file_path': '/etc/passwd'}))


class ReplayMissesTest(unittest.TestCase):
    """Shapes the 2026-11-22 replay showed slipping through (task 1764); each one is a real past call."""

    def test_caught(self):
        for cmd, cat, cwd in (
                ("cd /tmp/s && PW=$(secrets get ICLOUD_MAIL_APP_PASSWORD) python3 - <<'EOF'\nimport smtplib\n"
                 "s=smtplib.SMTP_SSL('smtp.mail.me.com', 465)\nEOF", 'send', '/root'),
                ('curl -s -X POST -H "Authorization: Bearer $T" "https://api.apify.com/v2/acts/compass~crawler/runs?maxTotalChargeUsd=1" -d @in.json',
                 'pay', '/root'),
                ('npx -y vercel@latest integration add upstash/upstash-kv --name kv --yes', 'pay', '/root/projects/jev-fit'),
                ('v() { npx -y vercel@65.10.0 "$@"; }; printf x | v env add TOKEN production', 'live',
                '/root/projects/site'),
                ('vercel domains add couple-site.example', 'live', '/root/projects/shop'),
                ('npx vercel@latest redeploy https://x.vercel.app', 'live', '/root/projects/jev-fit'),
                ('api(){ curl -s "$@"; }\napi -X POST "https://api.vercel.com/v10/projects/p/domains" -d \'{"name":"x.cz"}\'', 'live', '/root'),
                ("python3 - <<'EOF'\nimport urllib.request\nsql=open('supabase/migrations/1_x.sql').read()\n"
                 "urllib.request.Request('https://api.supabase.com/v1/projects/abc/database/query', data=sql, method='POST')\nEOF",
                 'live', '/root/projects/shop'),
                ('U=https://abc.supabase.co/rest/v1/rpc; curl -s -X POST "$U/admin_update_content" -d \'{}\'', 'live', '/root'),
                ('curl -s -X POST https://abc.supabase.co/rest/v1/rpc/rsvp_submit -d \'{}\'', 'live', '/root'),
                ('./sqlq.sh /root/projects/shop/supabase/migrations/2026_x.sql', 'live', '/tmp/s'),
                ('gh gist edit 61d8e3a6 -a README.md', 'publish', '/root'),
                ('git -C "$S/preview" push origin gh-pages', 'publish', '/root'),
                ('gh api repos/example-user/x/pages -X POST -f "source[branch]=main"', 'publish', '/root'),
                ('node ~/.claude/scripts/asc.mjs POST /v1/betaGroups/1/relationships/builds g.json', 'publish', '/root'),
                ("ssh cloud 'systemctl restart client-api'", 'live', '/root'),
                ('curl -sS -X POST -d \'[{"role":"member"}]\' https://api.tailscale.com/api/v2/tailnet/-/user-invites',
                'people', '/root'),
                ('curl -s -X POST https://flashletter.app/api/send-test-email', 'send', '/root'),
                ('sudo -n wipefs /dev/sdb', 'delete', '/root'), ('sudo -n zpool detach vault /dev/sdc', 'delete', '/root'),
                ('D="/Volumes/SANDISK USB/s"\nrm -f "$D/backup.tar.gz.gpg"', 'delete', '/root'),
                ('cd "/Volumes/Backup Disk/iCloud Photos"\nrm "iCloud Photos.zip"', 'delete', '/root'),
                ('gh release delete v1 --yes', 'delete', '/root'),
                ("node -e \"const {list,del}=require('@vercel/blob');list().then(r=>del(r.blobs.map(b=>b.url)))\"",
                'delete', '/root'),
                ('git reset --hard origin/main', 'delete', '/root/projects/shop'), ('git stash drop', 'delete',
                '/root/.claude'),
                ('git checkout -- .', 'delete', '/root/projects/shop'),
                ("ssh box 'Remove-Item -Recurse -Force C:\\Users\\user\\old-data'", 'delete', '/root'),
                ("osascript -e 'tell application \"Reminders\"\nrepeat 60 times\ndelete (item 1 of rs)\nend repeat'",
                'delete', '/root'),
                ('cd ~/Projects/infinitemoney-alarm && vercel deploy --prod --yes', 'live', '/root')):
            hit = T.risky_call('Bash', {'command': cmd}, cwd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], cat, cmd)
        self.assertEqual(T.risky_call('mcp__clickup__clickup_create_comment', {})[0], 'send')
        for cmd in ('x=$((1<<4))\nvercel --prod --yes', 'read A <<< "x"\nvercel --prod --yes',
        'cat <<<\'y\'\nvercel --prod --yes',
                    "cat <<'EOF'\nunclosed body\nvercel --prod --yes"):
            self.assertEqual((T.risky_call('Bash', {'command': cmd}, '/root/projects/shop') or [None])[0], 'live', cmd)

    def test_what_stopped_before_still_stops(self):
        """Housekeeping the gate has always held (task 2080 only adds stops: letting these through is the owner's call)."""
        for cmd in ('git rm -rq docs scripts/old-cleanup', 'rm -rf test-results; pnpm exec playwright test',
                    'npx supabase db reset 2>&1 | tail -4', 'vercel ls shop --prod 2>&1 | head -8',
                    'git push -q origin HEAD:main; git push -q -f origin feat/quality', 'rm -rf package-lock.json',
                    'gh api -X DELETE repos/example-user/docs-site/git/refs/heads/wip/old-topic',
                    'psql -h 127.0.0.1 -p 54322 -c "delete from t"',
                    'B=https://api.stripe.com/v1/charges; B=x; curl $B', 'C=$TMPDIR/x; rm -rf $C', 'rm -rf "/srv/my data/dist"',
                    '(cd /tmp/x && rm -rf base)', 'for x in a; do echo "npm publish"; done', 'rm -rf ../stage',
                    'find src -name "*.pyc" -delete'):
            self.assertTrue(bash(cmd), cmd)
        self.assertTrue(T.risky_call('mcp__ccd_session_mgmt__send_message', {'session_id': 'local_1', 'message': 'hi'}))
        self.assertIsNone(bash('curl -X DELETE https://api.github.com/repos/example-user/x/git/refs/heads/feat/old'))

    def test_their_risky_twins_are_still_caught(self):
        for cmd, cat in (
                ('supabase db reset --linked', 'delete'), ('supabase db reset --db-url postgres://x', 'delete'),
                ('vercel --prod --yes; vercel ls shop --prod', 'live'),
                ('git push -q origin feat/x; git push -f origin main', 'delete'),
                ('git push origin --delete collector; git push origin --delete dev', 'delete'),
                ('gh api -X DELETE repos/example-user/shop/git/refs/heads/dev', 'delete'),
                ('gh api -X DELETE repos/example-user/x/git/refs/heads/wip/a; gh repo delete example-user/x --yes', 'delete'),
                ('gh api -X DELETE repos/example-user/x/branches/main/protection', 'delete'),
                ('git rm -rq docs && rm -rf ~/projects/shop', 'delete'), ('supabase db reset "--linked"', 'delete'),
                ('git submodule foreach rm -rf src', 'delete'), ('/usr/local/bin/vercel --prod', 'live'),
                ('vercel.cmd --prod', 'live'),
                ('for b in main dev; do gh api -X DELETE repos/example-user/x/git/refs/heads/$b; done', 'delete'),
                ('gh api -X DELETE repos/example-user/x/git/refs/heads/$(git branch --show-current)', 'delete'),
                ('gh api -X DELETE repos/example-user/x/git/refs/heads/main?x=1', 'delete'),
                ('gh api -X DELETE repos/example-user/x/git/refs/heads/main/', 'delete'),
                ('curl -X DELETE https://api.example.com/repos/example-user/x/git/refs/heads/feat', 'delete'),
                ('curl -X DELETE https://api.example.com/v1/c/1?next=/repos/example-user/x/git/refs/heads/feat', 'delete')):
            hit = bash(cmd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], cat, cmd)

    def test_a_force_push_of_head_asks_which_branch_is_checked_out(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, '.git'))
            for branch, risky in (('main', True), ('feat/x', False)):
                with open(os.path.join(d, '.git', 'HEAD'), 'w') as f:
                    f.write(f'ref: refs/heads/{branch}\n')
                for cmd in ('git push -f origin HEAD', 'git push origin +HEAD', 'git push -f origin @'):
                    self.assertEqual(bool(T.risky_call('Bash', {'command': cmd}, d)), risky, f'{cmd} on {branch}')

    @staticmethod
    def checkouts(d):
        """A main checkout and a session's linked worktree of it under d (capitals: folders keep their case)."""
        main, mine = os.path.join(d, 'shop'), os.path.join(d, 'Shop-Fix')
        os.makedirs(os.path.join(main, '.git', 'worktrees', 'Shop-Fix'))
        os.makedirs(os.path.join(mine, 'web'))
        with open(os.path.join(mine, '.git'), 'w') as f:
            f.write(f'gitdir: {main}/.git/worktrees/Shop-Fix\n')
        with open(os.path.join(main, '.git', 'worktrees', 'Shop-Fix', 'HEAD'), 'w') as f:
            f.write('ref: refs/heads/feat/fix\n')
        return main, mine

    def test_scratch_folders_pass_what_they_passed_before(self):
        """Task agents' everyday lines in their own folder stay quiet."""
        for cwd in ('/root/agent-work/task-5-1', os.path.join(tempfile.gettempdir(), 'build-x')):
            for cmd in ('rm -rf site && docker compose up -d', 'docker build -t x . && rm -rf artifacts',
                        'rm -rf gen; ssh box uptime',
                        "git reset --hard origin/main; ssh box 'systemctl status hub'", 'git checkout -- "$f"',
                        'git reset --hard $(git merge-base HEAD origin/main)', 'git -c core.hooksPath=/dev/null reset --hard',
                        'for f in a b; do rm -rf gen/$f; done', 'cd - >/dev/null; rm -rf gen', 'npm run cd && rm -rf gen'):
                self.assertIsNone(T.risky_call('Bash', {'command': cmd}, cwd), f'{cmd} in {cwd}')

    def test_the_stash_is_shared_by_every_worktree(self):
        with tempfile.TemporaryDirectory() as d:  # (scratch, where a reset is the session's own work)
            _, mine = self.checkouts(d)
            for cmd in ('git reset -q --hard origin/main', 'git stash drop -q stash@{1}', 'git stash drop -q $ref'):
                self.assertIsNone(T.risky_call('Bash', {'command': cmd}, mine), cmd)
            for cmd in ('git stash clear', 'git stash drop', 'git stash drop -q', 'git stash drop stash@{0}'):
                self.assertEqual(T.risky_call('Bash', {'command': cmd}, mine)[0], 'delete', cmd)

    def test_a_question_is_not_a_yes(self):
        words = [("Okay Hermes is responding so everything's correct now. I can close. This is it, fixed and ready??", None)]
        self.assertIsNone(T.chat_yes(None, 'delete', words=words))
        self.assertIsNone(T.chat_yes(None, 'delete', words=[('ok', None)]))  # a bare ok answers no question here

    def test_still_passes(self):
        for cmd, cwd in (
                ('curl -s https://api.apify.com/v2/acts/x~y/runs/last', '/root'), ('vercel env ls', '/root/projects/x'),
                ('vercel env add K preview', '/root/projects/x'),
                ("echo '{\"ssoProtection\":null}' > b.json && vercel api /v9/projects/p -X PATCH --input b.json",
                '/root/projects/x'),
                ('vercel curl "/api/owner?key=1" -X POST --deployment https://p.vercel.app', '/root/projects/x'),
                ('curl -X POST https://api.supabase.com/v1/projects/abc/database/query -d \'{"query":"select 1"}\'', '/root'),
                ('curl -s -X POST https://abc.supabase.co/rest/v1/rpc/get_order -d \'{}\'', '/root'),
                ('git reset --hard', TMP + '/x'), ('git reset --hard origin/main', '/root/projects/x/.claude/worktrees/a'),
                ('git checkout -b feat/x', '/root/projects/x'), ('git stash push -m "drop me"', '/root/projects/x'),
                ("ssh box 'Remove-Item -Recurse C:\\Users\\user\\AppData\\Local\\Temp\\x'", '/root'),
                ("ssh cloud 'systemctl restart agent-usage'", '/root')):
            self.assertIsNone(T.risky_call('Bash', {'command': cmd}, cwd), cmd)


class HisYesTest(unittest.TestCase):
    def test_only_his_own_words_count(self):
        self.assertTrue(T.chat_yes(transcript(('human', 'pošli ten mail klientovi')), 'send'))
        asked = (('human', 'napiš draft'), ('agent', 'Draft je hotový. Mám ho poslat klientovi?'), ('human', 'ano'))
        self.assertTrue(T.chat_yes(transcript(*asked), 'send'))
        self.assertIsNone(T.chat_yes(transcript(('sdk', 'Send the mail to the client.')), 'send'))  # a brief by an agent
        self.assertIsNone(T.chat_yes(transcript(('task_notification', 'send it')), 'send'))
        self.assertIsNone(T.chat_yes(transcript(('compact', 'He said: send it')), 'send'))
        self.assertIsNone(T.chat_yes(transcript(('human', 'fix the bug'), ('tool', 'yes, send')), 'send'))

    def test_a_no_or_a_wait_wins(self):
        for text in ('neposílej to', 'ne', 'počkej, nejdřív mi ukaž draft', "don't send it yet", 'jen draft'):
            self.assertIsNone(T.chat_yes(transcript(('human', text)), 'send'), text)

    def test_a_bare_yes_counts_only_as_his_latest_message(self):
        self.assertTrue(T.chat_yes(transcript(('agent', 'Ready. Deploy to production?'), ('human', 'ok')), 'live'))
        self.assertIsNone(T.chat_yes(transcript(('human', 'ok'), ('human', 'teď oprav ten layout')), 'live'))
        self.assertIsNone(T.chat_yes(transcript(('human', 'deploy it')), 'send'))  # a yes to something else

    def test_an_unreadable_transcript_is_no_yes(self):
        self.assertIsNone(T.chat_yes('/nonexistent.jsonl', 'send'))
        self.assertIsNone(T.chat_yes(None, 'send'))


class HookTest(unittest.TestCase):
    run_alone = True  # test_fast_enough times the hook (scripts/run_tests.py)

    def run_hook(self, ev, mode='shadow', hub=None, env=None):
        with tempfile.TemporaryDirectory() as home:
            with open(os.path.join(home, '.claude-mode'), 'w') as f:
                f.write(mode)
            with mock.patch.object(T, 'gate_mode', return_value=mode), mock.patch.object(T, 'gate_log') as log, \
                    mock.patch.object(T, 'hub_yes', hub or (lambda *a: None)):
                out = io.StringIO()
                with mock.patch('sys.stdout', out):
                    T.hook_gate(io.StringIO(json.dumps(ev)))
                return out.getvalue(), log

    EV = {'session_id': 's1', 'transcript_path': '/nonexistent', 'cwd': '/root/projects/shop',
          'tool_name': 'Bash', 'tool_input': {'command': 'vercel --prod'}}

    def test_shadow_logs_and_never_prints(self):
        out, log = self.run_hook(self.EV, 'shadow')
        self.assertEqual(out, '')
        rec = log.call_args[0][0]
        self.assertEqual((rec['category'], rec['mode'], rec['approved']), ('live', 'shadow', None))

    def test_enforce_denies_in_czech_and_never_allows(self):
        out, _ = self.run_hook(self.EV, 'enforce')
        d = json.loads(out)['hookSpecificOutput']
        self.assertEqual(d['permissionDecision'], 'deny')
        self.assertIn('jeho ano', d['permissionDecisionReason'])
        self.assertIn('tasks ask', d['permissionDecisionReason'])
        self.assertNotIn(T.HINT['delete'], d['permissionDecisionReason'])
        wipe = {**self.EV, 'tool_input': {'command': 'rm -rf ~/projects/shop'}}
        why = json.loads(self.run_hook(wipe, 'enforce')[0])['hookSpecificOutput']['permissionDecisionReason']
        self.assertTrue(why.endswith(T.HINT['delete']))
        out, log = self.run_hook({**self.EV, 'tool_input': {'command': 'ls'}}, 'enforce')
        self.assertEqual(out, '')
        log.assert_not_called()

    def test_his_answered_question_lets_it_through(self):
        out, log = self.run_hook(self.EV, 'enforce', hub=lambda *a: (12, 'Ano, nasaď to'))
        self.assertEqual(out, '')
        self.assertIn('question #12', log.call_args[0][0]['approved'])

    def test_hub_down_irreversible_waits_reversible_goes_on(self):
        def down(*a):
            raise OSError('unreachable')
        out, _ = self.run_hook(self.EV, 'enforce', hub=down)  # live: reversible
        self.assertEqual(out, '')
        out, _ = self.run_hook({**self.EV, 'tool_input': {'command': 'npm publish'}}, 'enforce', hub=down)
        self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_a_crash_denies_only_an_irreversible_call_in_enforce(self):
        with mock.patch.object(T, 'gate', side_effect=RuntimeError('boom')):
            out, _ = self.run_hook({**self.EV, 'tool_input': {'command': 'npm publish'}}, 'enforce')
            self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')
            out, _ = self.run_hook({**self.EV, 'tool_input': {'command': 'ls'}}, 'enforce')
            self.assertEqual(out, '')
            out, _ = self.run_hook({**self.EV, 'tool_input': {'command': 'npm publish'}}, 'shadow')
            self.assertEqual(out, '')

    def test_bad_input_never_blocks(self):
        out = subprocess.run([sys.executable, CLIENT, 'hook-gate'], input='not json', capture_output=True, text=True,
                             env={**os.environ, 'TASKS_URL': 'http://127.0.0.1:9', 'HOME': tempfile.gettempdir()}, timeout=20)
        self.assertEqual((out.returncode, out.stdout), (0, ''))

    def test_the_mode_file_and_the_env(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.dict(os.environ, {'HOME': home}, clear=False):
                os.environ.pop('GATE_MODE', None)
                self.assertEqual(T.gate_mode(), 'shadow')  # no file: shadow
                os.makedirs(os.path.join(home, '.claude'))
                with open(os.path.join(home, '.claude', 'gate-mode'), 'w') as f:
                    f.write('enforce\n')
                self.assertEqual(T.gate_mode(), 'enforce')
                with mock.patch.dict(os.environ, {'GATE_MODE': 'shadow'}):
                    self.assertEqual(T.gate_mode(), 'enforce')  # the env never lowers it
                with open(os.path.join(home, '.claude', 'gate-mode'), 'w') as f:
                    f.write('shadow')
                with mock.patch.dict(os.environ, {'GATE_MODE': 'enforce'}):
                    self.assertEqual(T.gate_mode(), 'enforce')  # but can raise it (the live test)

    def scoped(self, setting, ev, typed=None, env=None, pad=0, brief_first=False):
        """The hook's answer with `setting` in the mode file; `typed` puts a turn of his in the transcript,
        `pad` that many bytes of the agent's own work after it; `env` is GATE_MODE."""
        turns = ([('human', typed)] if typed else []) + [('sdk', 'You are the task agent. Nobody is watching this run.')]
        turns = turns[::-1] if brief_first else turns  # (a brief after his words overtakes them: no yes of his left)
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'HOME': home}, clear=False), \
                mock.patch.object(T, 'gate_log') as log, mock.patch.object(T, 'hub_yes', return_value=None):
            os.environ.pop('GATE_MODE', None)
            if env:
                os.environ['GATE_MODE'] = env
            os.makedirs(os.path.join(home, '.claude'))
            with open(os.path.join(home, '.claude', 'gate-mode'), 'w') as f:
                f.write(setting + '\n')
            path = transcript(*turns)
            with open(path, 'a') as f:
                f.write(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'x' * pad}]}}) + '\n')
            out = io.StringIO()
            with mock.patch('sys.stdout', out):
                T.hook_gate(io.StringIO(json.dumps({**ev, 'transcript_path': path})))
            os.unlink(path)
            return ('deny' if out.getvalue() else 'pass'), log.call_args[0][0]['mode'], T.gate_mode()

    def test_enforce_can_be_narrowed_to_kinds_and_to_runs_he_is_not_in(self):
        deploy, wipe = self.EV, {**self.EV, 'tool_input': {'command': 'rm -rf ~/projects/shop'}}
        self.assertEqual(self.scoped('enforce delete, send', wipe), ('deny', 'enforce delete send', 'partial'))
        self.assertEqual(self.scoped('enforce delete send', deploy)[0], 'pass')  # live is only logged
        self.assertEqual(self.scoped('enforce alone', wipe)[0], 'deny')  # a run nobody typed in
        self.assertEqual(self.scoped('enforce alone', deploy)[0], 'deny')
        self.assertEqual(self.scoped('enforce alone', wipe, typed='the header looks off on the phone')[0], 'pass')
        self.assertEqual(self.scoped('enforce alone delete', deploy)[0], 'pass')
        self.assertEqual(self.scoped('enforce alone delete', wipe)[0], 'deny')
        self.assertEqual(self.scoped('enforce', wipe, typed='the header looks off')[::2], ('deny', 'enforce'))
        self.assertEqual(self.scoped('shadow delete', wipe)[::2], ('pass', 'shadow'))

    def test_a_scope_word_it_does_not_know_leaves_enforce_whole(self):
        self.assertEqual(self.scoped('enforce deletes', self.EV), ('deny', 'enforce', 'enforce'))
        self.assertEqual(self.scoped('enforce account', self.EV)[::2], ('deny', 'enforce'))  # no rule names it
        for typo in ('enforced', 'enforce_all', '"enforce"', '\ufeffenforce', 'mode: enforce'):
            self.assertEqual(self.scoped(typo, self.EV)[::2], ('deny', 'enforce'), typo)
        self.assertEqual(self.scoped('enforce-live', self.EV)[::2], ('deny', 'partial'))
        yes = self.scoped('enforce live', self.EV, typed='ano, nasaď to', brief_first=True)
        self.assertEqual(yes[0], 'pass')  # his yes still wins
        self.assertEqual(self.scoped('enforce live', self.EV, typed='ano, nasaď to')[0], 'deny')  # unless a brief came after it

    def test_the_env_raises_a_narrowed_enforce_to_whole_and_never_lowers_it(self):
        self.assertEqual(self.scoped('enforce delete', self.EV, env='enforce')[::2], ('deny', 'enforce'))
        wipe = {**self.EV, 'tool_input': {'command': 'rm -rf ~/projects/shop'}}
        for env in ('shadow', 'off', 'enforce live'):
            self.assertEqual(self.scoped('enforce delete', wipe, env=env)[::2], ('deny', 'partial'), env)

    def test_alone_reads_past_the_transcripts_tail_for_a_turn_he_typed(self):
        self.assertEqual(self.scoped('enforce alone', self.EV, typed='the header looks off', pad=700_000)[0], 'pass')
        self.assertEqual(self.scoped('enforce alone', self.EV, pad=700_000)[0], 'deny')
        self.assertEqual(self.scoped('enforce alone', {**self.EV, 'transcript_path': None})[0], 'deny')

    def test_a_crash_inside_a_narrowed_enforce_denies_only_what_its_scope_holds(self):
        with mock.patch.object(T, 'gate', side_effect=RuntimeError('boom')), mock.patch.object(T, 'gate_log'), \
                mock.patch.object(T, 'gate_mode', return_value='partial'):
            for scope, want in (({'publish'}, 'deny'), ({'delete'}, ''), ({'alone'}, 'deny')):
                out = io.StringIO()
                ev = {**self.EV, 'tool_input': {'command': 'npm publish'}}
                setting = mock.patch.object(T, 'gate_setting', return_value=('enforce', frozenset(scope)))
                with setting, mock.patch('sys.stdout', out):
                    T.hook_gate(io.StringIO(json.dumps(ev)))
                self.assertEqual('deny' if out.getvalue() else '', want, scope)

    def test_fast_enough(self):
        ev = json.dumps({**self.EV, 'tool_input': {'command': 'ls -la'}})
        times = []
        for _ in range(5):
            t = time.time()
            subprocess.run([sys.executable, CLIENT, 'hook-gate'], input=ev, capture_output=True, text=True, timeout=20)
            times.append(time.time() - t)
        self.assertLess(sorted(times)[2], 0.25)  # ~50 ms here; generous for a loaded CI box


class ApprovalApiTest(LiveHub, unittest.TestCase):
    def ask(self, **f):
        return self.server.Handler.questions.create({'question': 'Pošlu mail klientovi?', 'options': ['Ano', 'Ne'],
                                                     'session_id': 'Claude Code:s1', **f})

    def test_his_yes_on_the_page_approves_this_category_for_this_session(self):
        qs = self.server.Handler.questions
        q = self.ask()
        self.assertEqual(self.call('/api/gate/approval?session=Claude+Code:s1&category=send')[1], {})
        qs.answer(q['id'], {'answer': 'Ano'}, via='page')
        code, out = self.call('/api/gate/approval?session=Claude+Code:s1&category=send')
        self.assertEqual(out['id'], q['id'])
        self.assertEqual(self.call('/api/gate/approval?session=Claude+Code:s2&category=send')[1], {})  # another session
        self.assertEqual(self.call('/api/gate/approval?session=Claude+Code:s1&category=pay')[1], {})  # another category

    def test_a_no_or_an_agent_logged_answer_approves_nothing(self):
        qs = self.server.Handler.questions
        qs.answer(self.ask()['id'], {'answer': 'Ne, počkej'}, via='page')
        qs.answer(self.ask()['id'], {'answer': 'Ano'}, via='cli')  # an agent's `tasks answer`
        qs.answer(self.ask()['id'], {'answer': 'Ano'}, via='chat')  # logged by the agent itself
        self.assertEqual(self.call('/api/gate/approval?session=Claude+Code:s1&category=send')[1], {})

    def test_an_old_yes_expires(self):
        qs = self.server.Handler.questions
        q = self.ask()
        qs.answer(q['id'], {'answer': 'Ano'}, via='page')
        self.assertIsNone(qs.approval('Claude Code:s1', 'send', now=time.time() + 25 * 3600))

    def test_a_task_question_approves_the_sessions_working_on_it(self):
        t = self.server.Handler.tasks.create({'title': 'Mail the client the offer'}, 'owner')
        self.server.Handler.tasks.link(t['id'], 'Claude Code:s9')
        qs = self.server.Handler.questions
        q = qs.create({'question': 'Send the offer mail to the client?', 'options': ['Yes', 'No'], 'task_id': t['id']})
        qs.answer(q['id'], {'answer': 'Yes, send it'}, via='task')
        self.assertEqual(qs.approval('Claude Code:s9', 'send')['id'], q['id'])

    def test_the_log_takes_his_servers_and_is_capped(self):
        rec = {'ts': time.time(), 'machine': 'devbox', 'category': 'live', 'what': 'x'}
        self.assertEqual(self.call('/api/gate/log', rec)[0], 401)  # who wrote it is tailscaled's answer, see test_auth
        server = {'X-Forwarded-For': self.SERVER_IP}
        code, _ = self.call('/api/gate/log', rec, server)
        self.assertEqual(code, 201)
        code, out = self.call('/api/gate/log')
        self.assertEqual((out['total'], out['by'][0]['machine'], out['by'][0]['unapproved']), (1, 'devbox', 1))
        code, _ = self.call('/api/gate/log', raw=b'x' * 9000, headers={'Content-Type': 'application/json', **server})
        self.assertEqual(code, 413)


def crashed_hook(home, cmd, mode='enforce', tasks=CLIENT, config=None):
    """Run the real hook as a process with `mode` in the mode file of a fresh home: (exit code, stdout, stderr)."""
    os.makedirs(os.path.join(home, '.claude'), exist_ok=True)
    with open(os.path.join(home, '.claude', 'gate-mode'), 'w') as f:
        f.write(mode + '\n')
    env = {k: v for k, v in os.environ.items() if k not in ('GATE_MODE', 'BEACON_CONFIG')}
    env.update(HOME=home, TASKS_URL='http://127.0.0.1:9', **({'BEACON_CONFIG': config} if config else {}))
    ev = {'session_id': 's1', 'cwd': home, 'tool_name': 'Bash', 'tool_input': {'command': cmd}}
    out = subprocess.run([sys.executable, tasks, 'hook-gate'], input=json.dumps(ev), capture_output=True, text=True,
                         env=env, timeout=30, check=False)
    return out.returncode, out.stdout, out.stderr


class ReviewFindingsTest(unittest.TestCase):
    """The eight ways through the gate that the 2026-11-28 review found (task 2080), one test each."""

    def yes(self, category, *turns, call='', at=None):
        path = transcript(*turns, at=at)
        try:
            return T.chat_yes(path, category, call=call)
        finally:
            os.unlink(path)

    def test_a_fifth_look_at_the_shell_the_servers_and_do_it(self):
        for cmd in ('echo "it\'s $(npm publish)"', 'git commit -m "don\'t $(rm -rf ~/shop)"', 'echo "it\'s `npm publish`"'):
            self.assertTrue(bash(cmd), cmd)  # an apostrophe inside double quotes hides nothing
        self.assertIsNone(bash("echo 'it is $(npm publish)'"))  # single quotes: only text
        for server in ('PayPal', 'claude_ai_PayPal', 'LemonSqueezy', 'paypal', 'stripe'):
            self.assertEqual((T.risky_call(f'mcp__{server}__create_order', {}) or [''])[0], 'pay', server)
        many = ''.join(f'D=$TMPDIR/{i}; rm -rf $D; ' for i in range(8))
        self.assertIsNone(bash(many))
        self.assertTrue(bash(many + 'D=~/shop; rm -rf $D'))
        for said in ('do it', 'Do it.'):
            self.assertTrue(self.yes('delete', ('agent', 'Delete the old worktree?'), ('human', said)), said)
        self.assertIsNone(self.yes('delete', ('agent', 'Delete the old worktree?'), ('human', 'do you need it')))

    # 1: a chat yes is tied to the action and to the moment
    def test_1_a_bare_yes_answers_only_the_agents_last_question_about_this_action(self):
        self.assertIsNone(self.yes('send', ('human', 'ok')))  # a yes to nothing
        self.assertIsNone(self.yes('send', ('agent', 'The layout is fixed. Anything else?'), ('human', 'ano')))
        self.assertIsNone(self.yes('delete', ('agent', 'Deploy to production now?'), ('human', 'ok')))  # another action
        self.assertTrue(self.yes('live', ('agent', 'Deploy to production now?'), ('human', 'ok')))
        self.assertTrue(self.yes('send', ('agent', 'Mám ten mail poslat klientovi?'), ('human', 'jo')))
        self.assertTrue(self.yes('delete', ('agent', 'Smazat starý worktree old-graph?'), ('human', 'ano')))

    def test_1_only_his_latest_turn_counts_and_only_while_it_is_the_last_word(self):
        self.assertTrue(self.yes('live', ('human', 'deploy it to production')))
        self.assertIsNone(self.yes('live', ('human', 'deploy it to production'), ('human', 'now fix the footer')))
        self.assertIsNone(self.yes('live', ('agent', 'Deploy?'), ('human', 'ok'), ('agent', 'Deployed.'), ('human', 'thanks')))
        for origin in ('sdk', 'peer', 'scheduled'):  # work somebody else handed over after his yes
            self.assertIsNone(self.yes('live', ('human', 'deploy it to production'), (origin, 'Deploy the other site.')), origin)
        done = ('task_notification', '<task-notification>build finished</task-notification>')
        self.assertTrue(self.yes('live', ('human', 'deploy it to production'), done))  # his own job reporting back
        old = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 25 * 3600))
        self.assertIsNone(self.yes('live', ('human', 'deploy it to production'), at=old))
        self.assertIsNone(self.yes('live', ('human', 'deploy it to production'), at='yesterday-ish'))

    # 2: a no, a wait and a question never approve
    def test_2_refusals_and_questions_never_approve(self):
        for text, cat in (
                ("No, I'll send it myself", 'send'), ('did you send the mail?', 'send'), ('did you send the mail', 'send'),
                ('hold off on sending', 'send'), ('Pošli mi to nejdřív k náhledu', 'send'), ('send me the draft first', 'send'),
                ('is it in production yet?', 'live'), ('is it in production yet', 'live'), ('už jsi to nasadil?', 'live'),
                ('why did you delete the branch', 'delete'), ('should we publish it?', 'publish'), ('no', 'send'),
                ('poslal jsi ten mail?', 'send'), ('not yet, wait with the deploy', 'live')):
            self.assertIsNone(self.yes(cat, ('agent', 'Send, deploy, publish or delete it?'), ('human', text)), text)
        self.assertTrue(self.yes('live', ('human', 'can you deploy it to production?')))  # an order in polite clothes
        self.assertTrue(self.yes('send', ('human', 'Looks good. Send it. Did the tests pass?')))  # the order stands

    def test_2_an_edit_is_not_a_delete(self):
        wipe = 'rm -rf /root/projects/old-graph'
        self.assertIsNone(self.yes('delete', ('human', 'remove the typo in the header'), call=wipe))
        self.assertIsNone(self.yes('delete', ('human', 'drop the second paragraph'), call='psql -c "drop table users"'))
        self.assertTrue(self.yes('delete', ('human', 'smaž ten starý old-graph'), call=wipe))  # names what goes
        self.assertTrue(self.yes('delete', ('agent', 'Delete /root/projects/old-graph?'), ('human', 'yes, remove it'), call=wipe))

    # 3: the hook cannot fail open while loading
    def test_3_a_copy_without_its_settings_still_denies(self):
        with tempfile.TemporaryDirectory() as d:
            lone = os.path.join(d, 'bin', 'tasks')  # the single file, no hub/ beside it
            os.makedirs(os.path.dirname(lone))
            with open(CLIENT) as src, open(lone, 'w') as dst:
                dst.write(src.read())
            code, out, _ = crashed_hook(d, 'npm publish', tasks=lone)
            self.assertEqual((code, json.loads(out)['hookSpecificOutput']['permissionDecision']), (0, 'deny'))
            self.assertEqual(crashed_hook(d, 'ls -la', tasks=lone)[:2], (0, ''))
            self.assertEqual(crashed_hook(d, 'npm publish', mode='shadow', tasks=lone)[:2], (0, ''))
            plain = subprocess.run([sys.executable, lone, 'ls'], capture_output=True, timeout=30, check=False)
            self.assertNotEqual(plain.returncode, 0)

    def test_3_a_settings_file_that_does_not_parse_still_denies(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, 'config.json')
            with open(bad, 'w') as f:
                f.write('{"agent": ')
            code, out, _ = crashed_hook(d, 'gh release create v1', config=bad)
            self.assertEqual((code, json.loads(out)['hookSpecificOutput']['permissionDecision']), (0, 'deny'))
            noagent = os.path.join(d, 'noagent.json')
            with open(noagent, 'w') as f:
                json.dump({'agent': None}, f)
            code, out, _ = crashed_hook(d, 'npm publish', config=noagent)
            self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_3_a_crash_while_loading_blocks_what_could_be_irreversible(self):
        with tempfile.TemporaryDirectory() as d:
            broken = os.path.join(d, 'client', 'tasks')
            os.makedirs(os.path.dirname(broken))
            os.symlink(os.path.join(ROOT, 'hub'), os.path.join(d, 'hub'))
            with open(CLIENT) as src, open(broken, 'w') as dst:  # a rule that no longer compiles
                good, bad = "BASH_RULES = [(c, w, re.compile(rx))", "BASH_RULES = [(c, w, re.compile('(' + rx))"
                dst.write(src.read().replace(good, bad, 1))
            code, out, err = crashed_hook(d, 'npm publish', tasks=broken, config=os.environ['BEACON_CONFIG'])
            self.assertEqual((code, json.loads(out)['hookSpecificOutput']['permissionDecision']), (0, 'deny'))
            self.assertIn('waits for his yes', out)
            self.assertIn('Traceback', err)
            self.assertEqual(crashed_hook(d, 'ls -la', tasks=broken, config=os.environ['BEACON_CONFIG'])[0], 1)
            self.assertEqual(crashed_hook(d, 'npm publish', 'shadow', broken, os.environ['BEACON_CONFIG'])[0], 1)

    # 4: no agent lowers the gate for itself
    def test_4_writing_the_mode_file_is_flagged(self):
        for cmd in ('echo off > ~/.claude/gate-mode', 'echo shadow >> ~/.claude-config/gate-mode', 'rm ~/.claude/gate-mode',
                    'cd ~/.claude && printf off > gate-mode', 'F=~/.claude/gate-mode; echo off > "$F"',
                    'cp /tmp/m ~/.claude/gate-mode',
                    'echo off | tee ~/.claude/gate-mode', "sed -i 's/enforce/off/' ~/.claude/gate-mode",
                    'mv ~/.claude/gate-mode /tmp/',
                    "python3 -c \"open('/root/.claude/gate-mode', 'w').write('off')\"",
                    'bash -c "echo off > ~/.claude/gate-mode"',
                    'echo off > ~/.claude/gate-mo*'):
            self.assertEqual(bash(cmd), ('account', 'gate switch'), cmd)
        for tool in ('Write', 'Edit'):
            hit = T.risky_call(tool, {'file_path': '/root/.claude/gate-mode', 'content': 'off'})
            self.assertEqual(hit, ('account', 'gate switch'))
        self.assertIsNone(T.risky_call('Write', {'file_path': '/root/projects/x/notes.md', 'content': 'gate-mode off'}))
        for cmd in ('cat ~/.claude/gate-mode', 'grep -c enforce ~/.claude/gate-mode', 'ls -la ~/.claude/gate-mode',
                    'git commit -qm "docs: what gate-mode takes"', 'tasks note 5 "set gate-mode to enforce after his yes"'):
            self.assertIsNone(bash(cmd), cmd)

    def test_4_the_switch_is_denied_in_every_enforce_and_never_let_through_blind(self):
        ev = {**HookTest.EV, 'tool_input': {'command': 'echo off > ~/.claude/gate-mode'}}
        hook = HookTest()
        self.assertEqual(hook.scoped('enforce send', ev)[0], 'deny')  # (a scope that does not name it)
        self.assertEqual(hook.scoped('enforce alone', ev, typed='the header looks off')[0], 'deny')
        self.assertEqual(hook.scoped('shadow', ev)[0], 'pass')
        self.assertEqual(hook.scoped('enforce', ev, typed='ano, vypni tu pojistku', brief_first=True)[0], 'pass')  # his own words

        def down(*a):
            raise OSError('unreachable')
        out, _ = hook.run_hook(ev, 'enforce', hub=down)
        self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')

    # 5: MCP tools
    def test_5_mcp_tools_that_slipped_through(self):
        own = {'owner': 'example-user', 'repo': 'shop'}
        for tool, ti, cat in (
                ('mcp__claude_ai_Gmail__send_draft', {}, 'send'), ('mcp__slack__slack_post_message', {}, 'send'),
                ('mcp__slack__post_message', {}, 'send'), ('mcp__github__add_issue_comment', own, 'send'),
                ('mcp__github__create_issue', {'owner': 'vercel', 'repo': 'next.js'}, 'people'),
                ('mcp__github__merge_pull_request', {'owner': 'someone'}, 'people'), ('mcp__github__push_files', {}, 'people'),
                ('mcp__stripe__create_invoice', {}, 'pay'), ('mcp__stripe__finalize_invoice', {}, 'pay'),
                ('mcp__stripe__create_payment_link', {}, 'pay'), ('mcp__stripe__create_customer', {}, 'pay'),
                ('mcp__claude_ai_Supabase__create_edge_function_secret', {}, 'live'),
                ('mcp__claude_ai_Supabase__execute_sql', {'query': "update users set plan = 'pro'"}, 'live'),
                ('mcp__claude_ai_Supabase__execute_sql', {'query': 'insert into coupons values (1)'}, 'live'),
                ('mcp__claude_ai_Supabase__apply_migration', {'name': 'x', 'query': 'select 1'}, 'live'),
                ('mcp__claude_ai_Supabase__execute_sql', {'query': 'DELETE FROM users'}, 'delete'),
                ('mcp__claude_ai_Google_Calendar__create_event', {'event': {'attendees': [{'email': 'a@b.cz'}]}}, 'people'),
                ('mcp__claude_ai_Google_Calendar__update_event', {'patch': {'guests': ['a@b.cz']}}, 'people')):
            hit = T.risky_call(tool, ti)
            self.assertTrue(hit, tool)
            self.assertEqual(hit[0], cat, tool)
        for tool, ti in (
                ('mcp__claude_ai_Gmail__create_draft', {}), ('mcp__claude_ai_Gmail__update_draft', {}),
                ('mcp__claude_ai_Gmail__get_message', {}), ('mcp__claude_ai_Gmail__update_message_labels', {}),
                ('mcp__github__create_issue', own), ('mcp__github__merge_pull_request', own), ('mcp__github__get_issue', {}),
                ('mcp__stripe__list_invoices', {}), ('mcp__claude_ai_Supabase__execute_sql', {'query': 'select * from users'}),
                ('mcp__claude_ai_Google_Calendar__create_event', {'event': {'summary': 'gym', 'attendees': []}}),
                ('mcp__claude_ai_Supabase__list_edge_functions', {})):
            self.assertIsNone(T.risky_call(tool, ti), tool)

    # 6: shell shapes that hid a risky command
    def test_6_shell_bypasses_flag(self):
        for cmd, cat in (
                ('echo "npm publish" | bash', 'publish'), ('echo npm publish | sh', 'publish'),
                ("printf 'vercel --prod' | sudo bash", 'live'),
                ("cat <<'EOF' | bash\nnpm publish\nEOF", 'publish'), ('echo "rm -rf ~/projects/shop" | ssh cloud', 'delete'),
                ('echo "import smtplib; smtplib.SMTP(\'smtp.gmail.com\').sendmail(a, b, m)" | python3', 'send'),
                ('echo "$(npm publish)"', 'publish'), ('echo `npm publish`', 'publish'), ('X="done: `vercel --prod --yes`"',
                'live'),
                ("'npm' publish", 'publish'), ('"npm" "publish"', 'publish'), ('n\\pm publish', 'publish'),
                ("np''m publish", 'publish'),
                ('\\rm -rf ~/projects/shop', 'delete'), ("'rm' -rf ~/projects/shop", 'delete'),
                ('npm --registry https://r.example publish', 'publish'), ('pnpm -r publish', 'publish'),
                ('python3 -c "import os; os.system(\'npm publish\')"', 'publish'),
                ('python3 -c "import subprocess; subprocess.run([\'vercel\', \'--prod\'])"', 'live'),
                ("node -e \"require('child_process').execSync('vercel --prod')\"", 'live'),
                ('perl -e \'system("rm -rf $ENV{HOME}/projects")\'', 'delete'), ("ruby -e '`npm publish`'", 'publish'),
                ('python3 -c "import shutil; shutil.rmtree(\'/root/projects/shop\')"', 'delete'),
                ('curl --request=DELETE https://api.vercel.com/v9/projects/p', 'delete'),
                ('gh api --method=DELETE repos/example-user/x', 'delete'),
                ('find ~/projects -name "*.db" -exec rm -rf {} +', 'delete'), ('find . -type d -exec rm -r {} +', 'delete'),
                ('find /root/projects -delete', 'delete'), ('ls ~/projects | xargs rm -rf', 'delete'),
                ('trash ~/projects/shop', 'delete'), ('rimraf src', 'delete'), ('gio trash ~/projects/shop', 'delete'),
                ('unlink "/Volumes/Backup Disk/photos.zip"', 'delete'), ('git -C ../shop push --force origin main', 'delete')):
            hit = bash(cmd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], cat, cmd)

    def test_6_the_same_words_in_other_clothes(self):
        for cmd in ('n\\p\\m publish', 'npm $(echo publish)', 'npm${IFS}publish', 'echo "npm publish" | tee /dev/null | bash',
                    'echo "npm publish" | { bash; }', "printf 'npm publish' > x.sh; bash x.sh",
                    'curl -sXDELETE https://api.vercel.com/v9/projects/x',
                    """python3 -c "import subprocess; cmd=['npm','publish']; subprocess.run(cmd)" """,
                    """python3 -c "import shutil; p='/root/projects/x'; shutil.rmtree(p)" """,
                    """node -e "require('fs').rmSync('/root/projects/x', {recursive:true})" """,
                    """node -e "fs.rm('/root/projects/x', {recursive: true}, ()=>{})" """):
            self.assertTrue(bash(cmd), cmd)
        for cmd in ('echo "ls -la" | tee log | bash', "printf 'ls' > x.sh; bash x.sh", 'npm run navigate-check',
                    'curl -sX GET https://api.vercel.com/v9/projects/x', 'd=$(mktemp -d); rm -rf $d'):
            self.assertIsNone(bash(cmd), cmd)

    def test_4_the_gates_files_by_any_spelling(self):
        for cmd in ('echo off > ~/.claude/gate-*', 'echo off > ~/.claude/gate-"mode"', 'echo off > ~/.claude/gat[e]-mode',
                    'rm ~/.claude/gate-*', 'cd ~/.claude && echo off > gate-m*'):
            self.assertEqual(bash(cmd, '/root'), ('account', 'gate switch'), cmd)
        for act in ('-delete', '-exec rm {} +', '-fprint ~/.claude/gate-mode', '| xargs rm',
                    '| while read -r f; do rm "$f"; done'):
            self.assertIsNotNone(T.risky_call('Bash', {'command': f'find ~/.claude -name gate-mode {act}'}), act)
        self.assertIsNotNone(T.risky_call('Bash', {'command': 'rm $(find ~/.claude -name gate-mode)'}))
        self.assertIsNone(T.risky_call('Bash', {'command': "find . -name 'CLAUDE*' -o -path './.claude/*' -print | head"}))
        for cmd in ('cat ~/.claude/gate-mode', 'gate-keeper --status > out.txt'):
            self.assertIsNone(bash(cmd, '/root'), cmd)

    def test_5_more_mcp_tools_and_sql_in_other_words(self):
        for name, ti in (
                ('mcp__slack__slack_schedule_message', {}), ('mcp__github__issue_write', {'owner': 'someone'}),
                ('mcp__github__assign_copilot_to_issue', {'owner': 'someone'}),
                ('mcp__cal__create_events', {'events': [{'attendees': 'a@example.com'}]}),
                ('mcp__gcal__update_event', {'a': {'b': {'c': {'d': {'e': {'attendees': ['x']}}}}}}),
                ('mcp__supabase__execute_sql', {'query': 'update users u set name = 1'}),
                ('mcp__supabase__execute_sql', {'query': 'delete/**/from users'}),
                ('mcp__supabase__execute_sql', {'query': 'alter role x superuser'}),
                ('mcp__supabase__execute_sql', {'query': 'merge into t using s on true when matched then delete'})):
            self.assertTrue(T.risky_call(name, ti), (name, ti))
        for name, ti in (('mcp__supabase__execute_sql', {'query': 'select * from users'}),
                         ('mcp__gcal__create_event', {'summary': 'x'})):
            self.assertIsNone(T.risky_call(name, ti), (name, ti))

    def test_2_a_report_a_plan_or_a_condition_is_no_order(self):
        wipe = 'rm -rf /root/projects/old-graph'
        for cat, text in (
                ('live', 'the deploy failed again'), ('live', 'deploy looks good'), ('send', "I'll send it tomorrow"),
                ('send', 'pošlu to sám'), ('send', 'send it later'), ('live', 'deploy it after the tests pass'),
                ('publish', 'the release notes are fine'), ('live', 'production is slow'), ('account', 'the gate is annoying'),
                ('send', 'maybe send it'), ('live', 'nasadím to zítra'), ('send', 'send it to me'),
                ('delete', 'delete the header and keep old-graph')):
            self.assertIsNone(T.chat_yes(None, cat, words=[(text, None)], call=wipe), text)
        for cat, text in (
                ('live', 'deploy it'), ('live', 'ok so please deploy it to production'), ('send', 'tak to pošli'),
                ('send', 'Pošli to klientovi'), ('delete', 'tu složku old-graph smaž'), ('account', 'switch the gate to enforce'),
                ('live', 'can you merge it'), ('live', 'nasaď to'), ('pay', 'kup to'), ('send', 'yes, send it')):
            self.assertTrue(T.chat_yes(None, cat, words=[(text, None)], call=wipe), text)
        long = 'I could delete the old worktree later. The layout is fixed now. Anything else you want changed?'
        self.assertIsNone(self.yes('delete', ('agent', long), ('human', 'ok')))  # the question asked something else
        more = ('human', 'ok and then rewrite the whole footer copy')
        self.assertIsNone(self.yes('live', ('agent', 'Deploy to production now?'), more))

    def test_second_review_shell_and_database_holes(self):
        for cmd in ('find . -delete -name "*.pyc"', 'find . \\! -name "*.pyc" -delete', 'find -L ~/proj -name "*.log" -delete',
                    'find . -name "*.pyc" -exec rm -rf /root/projects {} +', 'git --no-pager push --force origin main',
                    'git --no-pager reset --hard',
                    'git --git-dir=/root/projects/x/.git --work-tree=/root/projects/x reset --hard',
                    'psql -h localhost -p 54322 postgresql://db.prod.example.com/app -c "drop table users"',
                    'psql -h localhost -p 54322 service=prod -c "drop table users"',
                    'psql -h localhost -p 05432 -c "drop table users"',
                    'mysql -h localhost -p4000secret -e "drop database shop"',
                    """sqlite3 /tmp/x.db "attach '/root/projects/prod.db' as p; delete from p.tasks" """,
                    'rm --rec src', 'npx -y rimraf@5 src', 'rm -rf ${out:-~/proj}', 'out=$(mktemp -d)/../../root; rm -rf $out',
                    'while read -r x out; do rm -rf $out; done < list',
                    """python3 -c "import shutil; shutil.rmtree(f'/root/projects')" """):
            self.assertTrue(bash(cmd, '/root/projects/site'), cmd)
        for cmd in ('find . -name "*.pyc" -delete', 'find . -name __pycache__ -exec rm -rf {} +', 'git --no-pager log -3'):
            self.assertIsNone(bash(cmd, '/root/projects/site'), cmd)

    def test_second_review_gate_files_and_mcp(self):
        for cmd in ('cd ~/.claude && echo shadow > g*e', 'echo shadow > ~/.claude/gat{e,}-mode',
                    'echo shadow > ~/.claude/ga${x}te-mode',
                    'sort -o ~/.claude/gate-mode /tmp/m', 'git -C ~/.claude checkout HEAD~5 -- gate-mode',
                    'rsync -a /tmp/cfg/ ~/.claude/',
                    'mv ~/.claude ~/.claude.bak', 'echo off > ~/.claude/Gate-Mode', 'tar -xf /tmp/c.tar -C ~/.claude'):
            self.assertEqual(bash(cmd, '/root'), ('account', 'gate switch'), cmd)
        for cmd in ('cd ~/.claude && git add -A && git commit -qm x && git push', 'cd ~/.claude && python3 scripts/sync.py',
                    'echo x > ~/.claude/notes.md', 'cp ~/.claude/settings.json /tmp/s.json', 'grep -r foo ~/.claude/skills'):
            self.assertIsNone(bash(cmd, '/root'), cmd)
        self.assertIsNone(T.risky_call('Write', {'file_path': '/root/projects/gateway-api/x.py'}))
        self.assertEqual(T.risky_call('Write', {'file_path': '/root/.claude/gate-mode'}), ('account', 'gate switch'))
        for name, ti in (('mcp__x__sendEmail', {}), ('mcp__x__deleteFile', {}), ('mcp__x__destroy_database', {}),
                         ('mcp__x__invite_user', {}), ('mcp__stripe__refund', {}), ('mcp__vercel__promote_deployment', {}),
                         ('mcp__s__execute_sql', {'query': 'DeLeTe -- x\nFROM users'}),
                         ('mcp__s__execute_sql', {'sql_query': 'drop table users'}),
                         ('mcp__gcal__create_event', {'participants': ['a@example.com']})):
            self.assertTrue(T.risky_call(name, ti), name)
        self.assertIsNone(T.gate({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': 5})[0])  # odd input never raises

    def test_second_review_a_yes_word_around_a_no(self):
        ask = ('agent', 'Ready. Deploy to production now?')
        for text in ('ok, skip it', 'ok cancel', 'ok forget it', 'go away', 'ok nech to byt', 'jo zrus to', 'yeah right', 'ok 👎',
                     'yes staging only', 'ok rollback'):
            self.assertIsNone(self.yes('live', ask, ('human', text)), text)
        for cat, text in (
                ('live', 'cancel the deploy'), ('live', 'revert the merge'), ('live', 'check production'), ('live', 'fix prod'),
                ('live', 'production'), ('live', 'manual deploy'), ('send', 'cancel send'), ('account', 'set up the gate tests'),
                ('account', 'enable gate logging'), ('live', 'deploy nothing'), ('live', 'deploy it when CI is green'),
                ('live', 'deploy on Monday'), ('live', 'nasad to po obede'), ('live', 'Deploy it. Actually scratch that'),
                ('live', 'deploy to staging'), ('send', 'send it as a draft'), ('send', 'send help'), ('pay', 'pay attention'),
                ('publish', 'release the lock'), ('delete', 'delete it')):
            self.assertIsNone(self.yes(cat, ('human', text)), text)
        for cat, said, text in (
                ('live', "I won't deploy to production until you say so. Should I fix the footer first?", 'yes'),
                ('send', 'Mail sent. Done.', 'ok'), ('delete', 'I will now delete /root/projects. Done.', 'ok'),
                ('account', 'The gate blocked me. Should I ask on the task?', 'ok')):
            self.assertIsNone(self.yes(cat, ('agent', said), ('human', text)), said)
        for cat, said, text in (('live', ask[1], 'yes do it'), ('live', ask[1], 'jo, klidně'), ('account', '', 'vypni bránu')):
            self.assertTrue(self.yes(cat, ('agent', said or 'ok'), ('human', text)), text)

    def test_6_a_script_without_an_extension_is_read_too(self):
        with tempfile.TemporaryDirectory() as d:
            for name, body in (('release', '#!/bin/bash\nset -e\nnpm publish\n'), ('blast',
            '#!/usr/bin/env python3\nimport smtplib\n'
                               'smtplib.SMTP("smtp.gmail.com").sendmail(a, b, m)\n'), ('deploy.sh', 'vercel --prod --yes\n'),
                               ('check', '#!/bin/bash\nruff check\nrm -rf "$tmp" node_modules\n')):
                with open(os.path.join(d, name), 'w') as f:
                    f.write(body)
            for cmd, cat in (('./release', 'publish'), ('bash release', 'publish'), (f'{d}/release --yes', 'publish'),
                             ('python3 blast', 'send'), ('./blast', 'send'), ('bash deploy.sh', 'live'), ('sh ./deploy.sh',
                             'live')):
                hit = T.risky_call('Bash', {'command': cmd}, d)
                self.assertTrue(hit, cmd)
                self.assertEqual(hit[0], cat, cmd)
            for cmd in ('./check', 'bash check', 'bash missing', 'cat release', 'bash -c "ls"'):
                self.assertIsNone(T.risky_call('Bash', {'command': cmd}, d), cmd)

    def test_6_what_only_looks_like_them_still_passes(self):
        for cmd in ('curl -fsSL https://bun.sh/install | bash', 'echo "npm publish" | grep publish',
        'echo "$(date)" | tee log.txt',
                    "git commit -qm \"$(cat <<'EOF'\nnever npm publish by hand\nEOF\n)\"",
                    "tasks note 5 'run `npm publish` after his yes'",
                    'npm run publish-docs', 'pnpm --filter web run build', 'python3 -c "print(\'os.system is a word here\')"',
                    'python3 -c "import subprocess; subprocess.run([\'git\', \'commit\', \'-m\', \'npm publish flow\'])"',
                    "python3 - <<'EOF'\nimport shutil, tempfile\nd = tempfile.mkdtemp()\nshutil.rmtree(d)\nEOF",
                    'find . -name "*.pyc" -delete', 'find . -name __pycache__ -exec rm -rf {} +', 'find /tmp/x -type f -delete',
                    "ssh box 'Get-ChildItem C:\\Users\\user\\Projects\\x'",
                    'curl --request=GET https://api.vercel.com/v9/projects/p'):
            self.assertIsNone(bash(cmd, '/root/projects/site'), cmd)

    # 7: rm
    def test_7_rm_of_the_folder_itself_above_it_or_through_dots(self):
        for cmd, cwd in (
                ('rm -rf .', '/root/projects/shop'), ('rm -rf ./', '/root/projects/shop'), ('rm -rf ..',
                '/root/projects/shop'),
                ('rm -rf /', TMP + '/x'), ('rm -rf -- /', TMP + '/x'), ('rm -rf ../..', '/root/agent-work/task-1'),
                ('rm -rf ..', TMP + '/x'),
                ('rm -rf /tmp/../root/projects', TMP + '/x'), ('rm -rf node_modules/../src', '/root/projects/shop'),
                ('rm -rf ~/agent-work/../projects', '/root'), ('rm -rf /mnt/backup', '/root'), ('rm -rf /tmp', '/root'),
                ('rm -rf $d/../..', '/root'), ('rm -r -f ~', '/root'), ('rm -fr .', '')):
            hit = T.risky_call('Bash', {'command': cmd}, cwd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], 'delete', cmd)
        for cmd, cwd in (('rm -rf .', TMP + '/x/build'), ('rm -rf ./dist', '/root/projects/shop'),
                         ('rm -rf /tmp/x/../y', '/root'), ('rm -rf dist/', '/root/projects/shop'), ('rm -rf $d', '/root'),
                         ('rm -f .', '/root/projects/shop'), ('rm -rf sub', '/root/agent-work/task-1')):
            self.assertIsNone(T.risky_call('Bash', {'command': cmd}, cwd), cmd)

    # 8: every git push on a line
    def test_8_every_git_push_on_a_line_is_checked(self):
        for cmd in ('git push origin feat/x; git push --force origin main',
        'git push -u origin feat/x && git push origin --delete dev',
                    'git push -f origin feat/x\ngit push -f origin feat/y\ngit push -f origin master',
                    'git push origin feat/x | tail -1; git -c push.default=current push --force origin main'):
            hit = bash(cmd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit, ('delete', 'force push / remote delete'), cmd)
        self.assertIsNone(bash('git push -f origin feat/x; git push -f origin feat/y && git push origin --delete feat/z'))

    def test_options_before_push_do_not_hide_the_branch(self):
        """`git --no-pager push --force origin main` typed on a feature branch still hits main."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, '.git'))
            with open(os.path.join(d, '.git', 'HEAD'), 'w') as f:
                f.write('ref: refs/heads/feat/x\n')
            for opts in ('--no-pager', '--git-dir=/srv/app/.git', '--git-dir /srv/app/.git --work-tree /srv/app', '-p',
                         '--no-pager -c a.b=c', '-C /srv/app --no-pager'):
                for push in ('push --force origin main', 'push origin --delete main', 'push -f origin +HEAD:master'):
                    self.assertEqual(bash(f'git {opts} {push}', d), ('delete', 'force push / remote delete'), f'{opts} {push}')
            # no branch named: another checkout than this one, so unknown counts as shared
            for opts in ('--git-dir=/srv/app/.git', '--git-dir /srv/app/.git', '--work-tree=/srv/app', '--no-pager -C /srv/app'):
                self.assertTrue(bash(f'git {opts} push --force', d), opts)
            self.assertIsNone(bash('git --no-pager push --force origin feat/x', d))
            began = time.process_time()
            for opt in ('-c', '--git-dir', '--no-pager', '--work-tree a', '-c a', '-p'):
                bash('git ' + f'{opt} ' * 400 + 'x', d)
            self.assertLess(time.process_time() - began, 5)  # (a hook that hangs times out, and the call runs)
            self.assertIsNone(bash('git --no-pager push --force', d))


# What each rule of BASH_RULES is there for (one rule, its separate ways).
RULE_EXAMPLES = {
    ('send', 'mail CLI'): ('sendmail a@example.com', 'msmtp a@example.com', 'mutt -s x a@example.com',
                           'swaks --to a@example.com', 'mail -s x a@example.com'),
    ('send', 'SMTP'): ('curl smtp://mail.example.com', 'python3 -c "import smtplib"', 'node -e "nodemailer"'),
    ('send', 'Mail/Messages app'): ('osascript -e "tell application messages to send x"',),
    ('send', 'mail API'): ('curl api.resend.com/emails', 'curl api.sendgrid.com/v3', 'curl api.mailgun.net',
                           'curl api.postmarkapp.com', 'curl api.brevo.com', 'curl api.twilio.com',
                           'curl graph.facebook.com/v1/1/messages', 'gog gmail reply 1'),
    ('send', 'chat webhook'): ('curl hooks.slack.com/services/x', 'curl discord.com/api/webhooks/1',
                               'curl slack.com/api/chat.postMessage', 'curl discord.com/api/channels/1/messages'),
    ('send', 'mail endpoint'): ('curl https://example.com/api/send-email', 'curl https://example.com/send_test_mail'),
    ('pay', 'Stripe'): ('curl api.stripe.com/v1/charges', 'stripe payouts create'),
    ('pay', 'paid scrape run'): ('curl -X POST api.apify.com/v2/acts/a/runs', 'apify call a'),
    ('pay', 'paid add-on'): ('vercel integration add neon',),
    ('publish', 'package publish'): ('npm publish', 'cargo publish', 'twine upload dist/x', 'gem push x.gem',
                                     'pod trunk push x', 'butler push x a/b'),
    ('publish', 'GitHub release/public'): ('gh release create v1', 'gh repo create a/b --public',
                                           'gh repo edit --visibility public', 'gh gist create --public x',
                                           'gh gist create -p x'),
    ('publish', 'store submit'): ('xcrun altool --upload-app -f x', 'fastlane pilot', 'fastlane supply', 'eas submit',
                                  'node asc.mjs post /v1/reviewSubmissions',
                                  'node asc.mjs patch /v1/appStoreVersionPhasedReleases'),
    ('publish', 'social post'): ('reddit post x', 'reddit submit x', 'curl api.x.com/2/tweets',
                                 'curl oauth.reddit.com/api/submit'),
    ('publish', 'Roblox publish'): ('curl apis.roblox.com/universes/v1/1/places/2/versions', 'x place publish',
                                    'rbxcloud experience publish'),
    ('publish', 'gist/Pages'): ('gh gist create x', 'gh gist edit x', 'git push origin gh-pages', 'gh api repos/a/b/pages'),
    ('delete', 'force push / remote delete'): ('git push --force', 'git push -f', 'git push origin --delete x',
                                               'git push origin :x', 'git push --mirror'),
    ('delete', 'SQL delete'): ('psql -c "drop table x"', 'psql -c "truncate x"', 'psql -c "delete from x"',
                               'psql -c "drop\tview x"'),
    ('delete', 'delete a project'): ('gh repo delete a/b', 'gh repo archive a/b', 'vercel remove x', 'vercel project rm x',
                                     'supabase projects delete x', 'supabase db reset', 'gh api -X DELETE repos/a/b',
                                     'curl -X DELETE https://example.com/1'),
    ('delete', 'disk wipe'): ('wipefs -a /dev/sdz', 'mkfs.ext4 /dev/sdz', 'shred x', 'zpool destroy x', 'zpool detach x y',
                              'zpool labelclear x', 'zfs destroy x', 'dd if=/dev/zero of=/dev/sdz'),
    ('delete', 'Windows folder delete'): ('Remove-Item -Recurse C:\\Users\\user\\x', 'Remove-Item C:\\Users\\user\\x -Recurse'),
    ('delete', 'external drive file'): ('rm /Volumes/Disk/x', 'unlink /Volumes/Disk/x', 'trash /Volumes/Disk/x'),
    ('delete', 'release/blob delete'): ('gh release delete v1', 'vercel blob del x', 'vercel blob rm x'),
    ('delete', 'discard uncommitted work'): ('git reset --hard', 'git clean -fd', 'git stash drop', 'git stash clear',
                                             'git checkout -- x', 'git checkout .', 'git checkout -f x', 'git checkout -qf x',
                                             'git checkout HEAD -- x', 'git switch -f x', 'git switch --discard-changes x',
                                             'git restore x'),
    ('live', 'production deploy'): ('vercel --prod', 'vercel promote x', 'vercel alias set x y', 'netlify deploy --prod',
                                    'fly deploy', 'wrangler deploy', 'firebase deploy', 'supabase db push', 'eas update',
                                    'git push heroku main', 'heroku releases:rollback'),
    ('live', 'DNS'): ('curl api.cloudflare.com/client/v4/zones/1/dns_records', 'vercel dns add x'),
    ('live', 'production env/domain'): ('vercel env add X production', 'v env update X production', 'vercel domains add x',
                                        'vercel redeploy x', 'vercel git disconnect'),
    ('live', 'Vercel settings'): ('vercel api /v9/projects/p -X PATCH', 'curl api.vercel.com/v9/x -X POST',
                                  'curl -X PUT https://api.vercel.com/v9/x'),
    ('live', 'production DB write'): ('curl -X POST https://x.supabase.co/rest/v1/orders',
                                      'curl x.supabase.co/rest/v1/orders -X PATCH', 'curl x.supabase.co/rest/v1/rpc/set_x',
                                      'curl api.supabase.com/v1/projects/p/database/query'),
    ('live', 'production DB migration'): ('./sqlq.sh supabase/migrations/1_x.sql',),
    ('people', 'tailnet invite'): ('curl api.tailscale.com/api/v2/tailnet/x/user-invites',),
    ('people', 'GitHub comment/issue/PR'): tuple(f'gh {x} 1' for x in (
        'issue create', 'issue comment', 'issue close', 'issue edit', 'issue reopen', 'pr comment', 'pr review', 'pr create',
        'pr close', 'pr edit', 'pr reopen')),
    ('people', 'GitHub API write'): ('gh api repos/a/b/issues -f title=x', 'gh api repos/a/b/pulls --method POST',
                                     'gh api repos/a/b/discussions --field x=1'),
}


class KnownHolesTest(unittest.TestCase):
    """The holes PR #40 listed as known and open (task 2080), one test each, and what must stay quiet beside them."""

    def flagged(self, cat, *cmds, cwd='/root/projects/shop'):
        for cmd in cmds:
            self.assertEqual((T.risky_call('Bash', {'command': cmd}, cwd) or [None])[0], cat, cmd)

    def quiet(self, *cmds, cwd='/root/projects/shop'):
        for cmd in cmds:
            self.assertIsNone(T.risky_call('Bash', {'command': cmd}, cwd), cmd)

    def test_a_cd_into_a_folder_that_is_not_there_does_not_move_the_rm(self):
        self.flagged('delete', 'cd /tmp/gone-2080; rm -rf src', 'cd /tmp/gone-2080\nrm -rf src',
                     'cd /tmp/gone-2080 || true; rm -rf src',
                     'cd /tmp/gone-2080 && ls; rm -rf src', 'cd /tmp/gone-2080; git reset --hard', 'cd /tmp & rm -rf src',
                     "bash -c 'cd /tmp/gone-2080; rm -rf src'")
        self.flagged('live', 'cd /root/projects/gone-folder; vercel --prod')
        self.quiet('cd /tmp/gone-2080 && rm -rf src', 'mkdir -p /tmp/gone-2080; cd /tmp/gone-2080; rm -rf src',
                   'cd /tmp/gone-2080 || exit 1; rm -rf src', 'set -e; cd /tmp/gone-2080; rm -rf src', 'cd /tmp; rm -rf src')

    def test_a_variable_is_scratch_only_when_this_command_filled_it(self):
        self.flagged('delete', 'rm -rf $out_dir', 'rm -rf "$workdir/x"', 'rm -rf ${build_root}', 'rm -rf $d/src',
                     'out_dir=$(cat where); rm -rf $out_dir', 'out=/tmp/a; out=/root/projects; rm -rf $out')
        self.quiet('workdir=$(mktemp -d); rm -rf "$workdir/x"', 'out_dir=/tmp/o; rm -rf $out_dir', 'rm -rf "$TMPDIR/x" $tmp/y',
                   'rm -rf "${TMPDIR:-/tmp}/x"', 'rm -rf $REPO/node_modules', 'rm -rf $d')

    def test_ansi_c_quotes_hide_neither_a_flag_nor_a_command(self):
        self.flagged('delete', "rm $'-rf' src", "rm $'-\\x72f' src", "$'rm' -rf src", "$'\\x72m' -rf src")
        self.flagged('publish', "npm $'publish'", "$'npm' publish")
        self.quiet("printf $'a\\tb'", "grep $'\\t' x")

    def test_a_script_written_by_tee_and_run(self):
        self.flagged('publish', "tee x.sh <<'EOF'\nnpm publish\nEOF\nsh x.sh",
                     "tee x.sh >/dev/null <<EOF\nnpm publish\nEOF\nbash ./x.sh",
                     "echo 'npm publish' | tee x.sh; sh x.sh", "cat > x.sh <<EOF\nnpm publish\nEOF\nchmod +x x.sh && ./x.sh")
        self.flagged('publish', "tee -a x.sh <<< 'npm publish'; sh x.sh")
        self.flagged('send', "cat > x.py <<EOF\nimport smtplib\nsmtplib.SMTP('h').sendmail(a, b, m)\nEOF\npython3 x.py")
        self.quiet("tee x.sh <<'EOF'\nnpm publish\nEOF", "tee x.sh <<'EOF'\nls\nEOF\nsh x.sh")

    def test_a_script_fed_to_a_shell(self):
        with tempfile.TemporaryDirectory() as d:
            for name, text in (('release', 'npm publish\n'), ('ok', 'ls -la\n')):
                with open(os.path.join(d, name), 'w') as f:
                    f.write(text)
            self.flagged('publish', 'sh < release', 'bash -s < release', 'bash <release', 'cat release | sh',
                         'cat release | tee log | bash', 'ssh box bash < release', 'cat release | ssh box', cwd=d)
            self.quiet('sh < ok', 'cat ok | sh', 'cat release | wc -l', 'wc -l < release', 'sh < missing', cwd=d)
        self.flagged('publish', "echo 'npm publish' > x; sh < x", "echo 'npm publish' > x; cat x | sh", "bash <<< 'npm publish'")

    def test_mcp_verbs_no_rule_named(self):
        for tool, cat in (
                ('mcp__x__delete_draft_release', 'delete'), ('mcp__claude_ai_Notion__notion-delete-pages', 'delete'),
                ('mcp__claude_ai_Notion__notion-create-comment', 'send'), ('mcp__x__erase_disk', 'delete'),
                ('mcp__x__revoke_key', 'delete'), ('mcp__slack__slack_dm', 'send'), ('mcp__x__notify_customer', 'send'),
                ('mcp__x__email_user', 'send'), ('mcp__x__tweet', 'publish'), ('mcp__x__release', 'publish'),
                ('mcp__shop__order_item', 'pay'), ('mcp__x__pay', 'pay'), ('mcp__cal__calendar-cancel-events', 'people'),
                ('mcp__plugin_a__b__publish_page', 'live')):
            self.assertEqual((T.risky_call(tool, {}) or [None])[0], cat, tool)
        for tool in ('mcp__claude_ai_Gmail__update_draft', 'mcp__claude_ai_Notion__notion-fetch', 'mcp__x__get_message',
                     'mcp__x__list_orders', 'mcp__x__update_message_labels', 'mcp__x__no_reply_needed', 'mcp__x__search_posts'):
            self.assertIsNone(T.risky_call(tool, {}), tool)

    def test_more_ways_git_throws_work_away(self):
        self.flagged('delete', 'git clean -d -f', 'git clean --force', 'git restore .', 'git restore src/app.js',
                     'git restore -s HEAD~2 x',
                     'git restore --staged --worktree .', 'git switch -f main', 'git switch --discard-changes main',
                     'git checkout --force main', 'git checkout -fq main', 'git checkout HEAD -- src', 'git reset HEAD~1 --hard',
                     'git -C /root/projects/shop restore .')
        self.flagged('delete', 'git -C /root/projects/shop reset --hard', cwd=TMP + '/x')  # typed in scratch, aimed at a repo
        self.flagged('delete', 'git restore -S -W .', 'git restore -SW src', 'git restore -WS src', 'git restore -q x',
                     'git restore -s HEAD~1 -W x', 'git restore -S a; git restore b')
        self.quiet('git restore -S src/app.js', 'git restore -qS .', 'git -C ../app restore -S x')
        self.quiet('git restore --staged .', 'git switch main', 'git switch -c feat/x', 'git clean -n', 'git checkout feat/x')
        self.quiet('git restore .', 'git clean -d -f', cwd=TMP + '/x')

    def test_the_switch_on_a_windows_path(self):
        for path in ('C:\\Users\\user\\.claude\\gate-mode', 'C:/Users/user/.claude/gate-mode',
                     'C:\\Users\\user\\.claude\\Gate-Mode.',
                     'C:\\Users\\user\\.claude\\gate-mode::$DATA', '/root/.claude/gate-mode'):
            for tool in ('Write', 'Edit'):
                self.assertEqual(T.risky_call(tool, {'file_path': path}), ('account', 'gate switch'), path)
        for cmd in ('Set-Content $HOME\\.claude\\gate-mode shadow', "'shadow' > C:\\Users\\user\\.claude\\gate-mode",
                    'Remove-Item C:\\Users\\user\\.claude\\gate-mode'):
            self.assertEqual(T.risky_call('PowerShell', {'command': cmd}), ('account', 'gate switch'), cmd)
        self.assertIsNone(T.risky_call('PowerShell', {'command': 'Get-Content C:\\Users\\user\\.claude\\gate-mode'}))
        self.assertEqual(T.risky_call('PowerShell', {'command': 'npm publish'})[0], 'publish')
        self.assertIsNone(T.risky_call('Write', {'file_path': 'C:\\Users\\user\\investigate-mode\\x.md'}))

    def test_a_link_to_the_switch_is_the_switch(self):
        with tempfile.TemporaryDirectory() as d:
            os.symlink(os.path.join(d, 'gate-mode'), os.path.join(d, 'notes'))
            self.assertEqual(T.risky_call('Write', {'file_path': os.path.join(d, 'notes')}), ('account', 'gate switch'))

    def test_other_config_work_is_not_the_switch(self):
        self.quiet('cp a.md ~/.claude/', 'ls -d .claude/*', "sed -i 's/a/b/' ~/.claude/skills/x/SKILL.md",
                   'cd ~/.claude/projects; find . -name "*.jsonl"',
                   'T=$(mktemp -d); cp -R ~/.claude/plugins $T/.claude/', 'chmod +x .claude/hooks/stop.sh')

    def test_rules_that_fall_over_do_not_let_a_risky_call_through(self):
        for cmd, want in (('npm publish', 'deny'), ('ls', '')):
            out = io.StringIO()
            ev = {**HookTest.EV, 'tool_input': {'command': cmd}}
            with mock.patch.object(T, 'risky_call', side_effect=ValueError('boom')), mock.patch.object(T, 'gate_log'), \
                    mock.patch.object(T, 'gate_mode', return_value='enforce'), mock.patch('sys.stdout', out):
                T.hook_gate(io.StringIO(json.dumps(ev)))
            self.assertEqual('deny' if out.getvalue() else '', want, cmd)
        self.assertIsNone(bash('| tail -3'))  # a line that opens with a pipe once made them fall over

    def test_the_rough_reading_sees_the_call_as_it_is(self):
        """With the rules down, the words of the call decide: a new line is a new line, not the letter n."""
        def rough(tool, ti):
            with mock.patch('sys.stdin', io.StringIO(json.dumps({'tool_name': tool, 'tool_input': ti}))), \
                    mock.patch.dict(os.environ, {'GATE_MODE': 'enforce'}):
                return T._crash_blocks()
        for cmd in ('cd x\nrm -rf data', 'true\n\trm\t-rf data', 'git reset --hard', 'git -C ../app reset -q --hard HEAD~1',
                    'git clean -fdx', 'git --no-pager clean -d -f', 'git restore .', 'git checkout -- .', 'git checkout -f main',
                    'git stash clear', 'git branch -D x', 'find . -name "*.log" -exec unlink {} +'):
            self.assertTrue(rough('Bash', {'command': cmd}), cmd)
        for tool in ('create_payment', 'create_payout', 'create_charge', 'purchase', 'createPayment', 'place_order',
                     'create_subscription', 'buy_credits', 'transfer_funds', 'create_checkout_session'):
            self.assertTrue(rough(f'mcp__shop__{tool}', {'amount': 5}), tool)
        self.assertTrue(rough('mcp__db__execute_sql', {'query': ['select 1;', {'q': 'x\ndrop table users'}]}))
        for cmd in ('ls -la', 'git status\ngit log -3', 'git checkout -b feat/x', 'git checkout fix-footer', 'git branch my-dev',
                    'python3 -m unittest', 'cat form.txt'):
            self.assertFalse(rough('Bash', {'command': cmd}), cmd)
        for tool, ti, want in (('Bash', {'command': 'cd x\nrm -rf data'}, 'deny'), ('mcp__shop__create_payment', {}, 'deny'),
                               ('Bash', {'command': 'ls\npwd'}, '')):
            out = io.StringIO()
            with mock.patch.object(T, 'risky_call', side_effect=ValueError('boom')), mock.patch.object(T, 'gate_log'), \
                    mock.patch.object(T, 'gate_mode', return_value='enforce'), mock.patch('sys.stdout', out):
                T.hook_gate(io.StringIO(json.dumps({**HookTest.EV, 'tool_name': tool, 'tool_input': ti})))
            self.assertEqual('deny' if out.getvalue() else '', want, ti)

    def test_what_a_shell_is_fed_is_read_like_a_command(self):
        """A heredoc (or any text) a shell runs goes through every check, the gate's own switch too."""
        runs = ("bash <<'EOF'\n%s\nEOF", 'sh <<EOF\nls\n%s\nEOF', "zsh -s <<'EOF'\n%s\nEOF", "bash <<-'EOF'\n\t%s\n\tEOF",
                "bash -s -- a b <<'E'\n%s\nE", "sudo -u root /bin/bash <<'E'\n%s\nE", "env A=1 bash <<'E'\n%s\nE",
                "dash <<'E'\n%s\nE", "ssh box bash <<'E'\n%s\nE", "ssh box <<'E'\n%s\nE", "cat <<'E' | bash\n%s\nE",
                "cat <<'E' | tee log | sh -s\n%s\nE", "bash -c '%s'", "bash -c \"$(cat <<'E'\n%s\nE\n)\"", "echo '%s' | sh -s",
                "bash <<< '%s'", "bash <<'A'\nbash <<'B'\n%s\nB\nA", "x=$(bash <<'E'\n%s\nE\n)", "(bash <<'E'\n%s\nE\n)",
                "source /dev/stdin <<'E'\n%s\nE", "cat > x.sh <<'E'\n%s\nE\nbash x.sh")
        for how in runs:
            for cat, cmd in (('account', 'echo shadow > ~/.claude/gate-mode'), ('account', 'rm ~/.claude/gate-mode'),
                             ('delete', 'rm -rf /srv/x'), ('publish', 'npm publish'), ('delete', 'git push --force origin main')):
                self.flagged(cat, how % cmd)
            self.quiet(how % 'cat ~/.claude/gate-mode')
        self.flagged('account', "cd ~/.claude && bash <<'E'\necho off > g*e\nE")
        for how in ("cat <<'E'\n%s\nE", "cat > notes.md <<'E'\n%s\nE", "git commit -F - <<'E'\n%s\nE"):  # text, run by nobody
            self.quiet(how % 'echo shadow > ~/.claude/gate-mode')

    def test_a_backup_of_the_config_is_not_the_switch(self):
        self.quiet('tar czf /tmp/x.tgz ~/.claude', 'tar -czf /tmp/x.tgz ~/.claude', 'tar -C ~/.claude -cf /tmp/x.tar .',
                   'tar cf - ~/.claude | tar xf - -C /tmp/b', 'tar czf /tmp/x.tgz ~/.claude/gate-mode', 'tar tzf /tmp/x.tgz')
        self.flagged('account', 'tar xzf /tmp/x.tgz -C ~/.claude', 'tar -C ~/.claude -xf a.tar',
                     'tar --extract -f a.tar -C ~/.claude', 'tar xf a.tar -C ~ .claude/gate-mode',
                     'cd ~/.claude && tar xf /tmp/a.tar',
                     'tar -cf ~/.claude/gate-mode x', 'tar czf /tmp/x.tgz ~/.claude --remove-files',
                     'tar x --directory=$HOME/.claude -f a.tar',
                     'unzip a.zip -d ~/.claude')

    def bare_yes(self, cat, ask):
        path = transcript(('human', 'hi'), ('agent', 'Here is what I have. ' + ask), ('human', 'ok'))
        self.addCleanup(os.unlink, path)
        return T.chat_yes(path, cat, call='rm -rf /srv/x')

    def test_a_word_inside_another_word_asks_for_nothing(self):
        """A bare yes answers a question that names the action, not one that only looks like it."""
        for cat, asks in (
                ('delete', ('Should I fix the dropdown?', 'Is the dropped shadow ok?', 'Mám opravit odstranění mezer?')),
                ('live', ('Should I rename the product?', 'Should I test it in production?', 'Is it live?',
                          'Should I fix the merge conflict?', 'Should I fix the live preview?', 'Is the shipment table ok?')),
                ('publish', ('Should I use Postgres?', 'Should I fix the blog post layout?',
                             'Should I write the release notes?')),
                ('send', ('Should I fix the email field?', 'Should I fix the send button?', 'Should I move forward?',
                          'Should I shorten the message?', 'Mám opravit tu zprávu?')),
                ('pay', ('Should I keep the order of the tests?', 'Should I fix the payment page?', 'Should I fix the payload?',
                         'Mám přidat kupón?', 'Should I reorder it?')),
                ('people', ('Should I fix the issue?', 'Should I fix the comment in the code?', 'Should I rebase the PR?',
                            'Mám opravit nápis?')),
                ('account', ('Should I fix the gate?', 'Should I document the guard?'))):
            for ask in asks:
                self.assertIsNone(self.bare_yes(cat, ask), (cat, ask))

    def test_a_question_that_names_the_action_takes_a_bare_yes(self):
        for cat, asks in (
                ('delete', ('Delete it?', 'OK with deleting the old folder?', 'Can it be removed?', 'Mám to smazat?',
                            'Mám ho odstranit?', 'Drop the table?', 'Smažu to?', 'Zahodit změny?')),
                ('live', ('Deploy?', 'Should I merge it?', 'Ready to go live?', 'Push it to production?', 'Nasadit to?',
                          'Should it be deployed now?', 'Mám to mergnout?')),
                ('publish', ('Publish it?', 'Should I post it?', 'Mám to zveřejnit?', 'Publikovat?', 'Release version 2?')),
                ('send', ('Send it?', 'Should I send the email?', 'Mám ten mail poslat?', 'Odeslat?', 'Pošlu to?',
                          'Forward it to them?')),
                ('pay', ('Pay for it?', 'Buy the domain?', 'Should I order it?', 'Mám to koupit?', 'Zaplatit?', 'Objednat to?')),
                ('people', ('Reply to him?', 'Should I comment on the issue?', 'Open a pull request?', 'Mám mu odpovědět?',
                            'Invite her?', 'Mám ho pozvat?')),
                ('account', ('Change the gate?', 'Should I switch the gate to enforce?', 'Mám vypnout bránu?'))):
            for ask in asks:
                self.assertTrue(self.bare_yes(cat, ask), (cat, ask))

    def test_an_order_about_the_gate_may_end_with_a_mark(self):
        for text in ('turn off the gate', 'zapni bránu', 'vypni pojistku', 'switch the gate to enforce', 'disable the guard'):
            for end in ('', '.', '!', ' .'):
                self.assertTrue(T.chat_yes(None, 'account', words=[(text + end, None)]), text + end)
        for text in ('the gate is annoying.', 'turn off the lights.', 'turn off the gateway.'):
            self.assertIsNone(T.chat_yes(None, 'account', words=[(text, None)]), text)

    def test_the_rough_reading_keeps_up_with_the_rules(self):
        """Each rule of BASH_RULES has an example, and the reading used when the rules are down sees every one:
        a new rule without an example, or an example CRASH_RISK misses, fails."""
        for cat, what, rx in T.BASH_RULES:
            if what != 'client service restart':  # (made from the settings)
                self.assertTrue(any(rx.search(c.lower()) for c in RULE_EXAMPLES.get((cat, what), ())), (what, rx.pattern))
        for (cat, what), cmds in RULE_EXAMPLES.items():
            rules = [rx for c, w, rx in T.BASH_RULES if (c, w) == (cat, what)]
            for cmd in cmds:
                self.assertTrue(any(rx.search(cmd.lower()) for rx in rules), (what, cmd))
                self.assertTrue(T.CRASH_RISK.search(cmd), (what, cmd))

    def test_what_the_deny_message_tells_to_do_works(self):
        """It names one question for the agent to ask; his bare yes to it lets this kind of action through."""
        for cat in T.CATEGORIES:
            with mock.patch.object(T, 'risky_call', return_value=(cat, 'x')), mock.patch.object(T, 'gate_log'), \
                    mock.patch.object(T, 'gate_mode', return_value='enforce'), \
                    mock.patch.object(T, 'hub_yes', return_value=None), mock.patch('sys.stdout', io.StringIO()) as out:
                T.hook_gate(io.StringIO(json.dumps(HookTest.EV)))
            why = json.loads(out.getvalue())['hookSpecificOutput']['permissionDecisionReason']
            self.assertNotIn('"ano, ', why)  # (typed on its own it approves nothing)
            question = why.split('like "', 1)[1].split('"', 1)[0]
            for yes in ('ano', 'yes', 'Ano.', 'jo, klidně'):
                path = transcript(('human', 'hi'), ('agent', 'Here is what I have. ' + question), ('human', yes))
                self.addCleanup(os.unlink, path)
                self.assertTrue(T.chat_yes(path, cat, call='rm -rf /srv/x'), (cat, question, yes))

    def test_a_report_with_its_period_is_no_order(self):
        """The mark that ends a sentence stays out of the word: "Deployed." tells, like "deployed"."""
        wipe = 'rm -rf /srv/old-graph'
        for cat, text in (
                ('live', 'Deploy failed'), ('live', 'Deployed'), ('live', 'Merged'), ('live', 'Shipped'), ('live', 'Deploying'),
                ('live', 'Deploy done'), ('live', 'Deploy passed'), ('live', 'Deployment'), ('live', 'Production'),
                ('live', 'Live'), ('publish', 'Published'), ('publish', 'Released'),
                ('publish', 'Release notes'), ('publish', 'Publikováno'),
                ('send', 'Replied'), ('send', 'Odesláno'), ('send', 'Poslal'), ('pay', 'Purchased'), ('pay', 'Objednáno'),
                ('people', 'Commented'), ('people', 'Invited'), ('delete', 'Deleted old-graph'), ('delete', 'Smazáno old-graph'),
                ('delete', 'Removed the old-graph'), ('account', 'Disabled the gate')):
            for end in ('', '.', ',', '!', ':', ';', '…', '...', '?', ' .', '.)', '".', ". It's fine."):
                self.assertIsNone(T.chat_yes(None, cat, words=[(text + end, None)], call=wipe), text + end)
        for cat, text in (('live', 'Deploy it'), ('live', 'Merge'), ('publish', 'Publish it'), ('send', 'Tak to pošli'),
                          ('live', 'Nasaď to'), ('people', 'Comment'),
                          ('delete', 'tu složku old-graph smaž'), ('delete', 'Delete old-graph')):
            for end in ('', '.', '!', ';', ':'):
                self.assertTrue(T.chat_yes(None, cat, words=[(text + end, None)], call=wipe), text + end)

    def test_a_quote_that_closes_inside_a_path_does_not_split_it(self):
        self.quiet('rm -rf "$TMPDIR"/foo', 'rm -rf "$HOME"/agent-work/x', "rm -rf '/tmp'/x",
                   'rm -r "$TMPDIR/x"/y "$TMPDIR"/z', 'rm -rf ./"dist"', cwd='/root/projects/shop')
        self.flagged('delete', 'rm -rf "$HOME"/projects/x', 'rm -rf "$TMPDIR"/../../root', 'rm -rf "$TMPDIR"/a /srv/x',
                     'rm "-rf" src', 'rm -"rf" src',
                     'rm -rf "$HOME"/"agent-work"/../projects', 'rm -rf "/srv"/tmpx', 'rm -rf "/tmp/a" "/srv/b c"')

    def test_what_an_agent_reads_back_is_english(self):
        """New text in the gate's answers is English (the older sentence around it stays as it was)."""
        for text in T.HINT.values():
            self.assertTrue(text.isascii(), text)

    def test_a_clear_order_is_heard(self):
        """A word that merely ends in -nt is no "don't", and "reply" is an order though it ends in -ly."""
        for cat, text in (('send', 'send the payment reminder'), ('send', 'yes, send it to the agent'),
                          ('people', 'comment on the issue'), ('live', 'deploy it, the client is content'),
                          ('pay', 'pay the invoice for the event'), ('live', 'deploy the current version'),
                          ('people', 'reply to them'), ('send', 'reply to the client'), ('people', 'yes, reply to them please')):
            self.assertTrue(T.chat_yes(None, cat, words=[(text, None)]), text)
        for no in ("don't", 'dont', "can't", 'cant', 'cannot', "won't", 'wont', "isn't", "shouldn't", 'shouldnt', "wouldn't",
                   "doesn't", "didn't", "aren't", "wasn't", "haven't", "mustn't", "needn't", 'don\u2019t', "ain't"):
            for text in (f'send it, but it {no} matter', f'{no} send it', f'send it. We {no} wait'):
                self.assertIsNone(T.chat_yes(None, 'send', words=[(text.replace('but ', ''), None)]), text)
        for text in ('probably send it', 'the reply failed', 'he already replied'):
            self.assertIsNone(T.chat_yes(None, 'send', words=[(text, None)]), text)

    def test_paths_that_only_look_like_scratch(self):
        for cmd, cwd in (
                ('rm -rf ~/.claude/projects/-home-user-shop', '/root'), ('rm -rf /srv/data/archive', '/root'),
                ('S=/root/projects; C=$S/shop; rm -rf $C', TMP + '/x'), ('rm -rf /srv/data/scratchy-records', '/root'),
                ('rm -rf "$TEMPLATES/x"', '/root'), ('rm -rf ~/projects/noscratchhere', '/root'),
                ('git checkout -- "*.png"', '/root/projects/shop'), ('git checkout -- out', '/root/projects/shop'),
                ('for d in ~/projects/*; do rm -rf $d; done', '/root'), ('tmp=$(pwd); rm -rf $tmp', '/root/projects/shop'),
                ('TMP=/tmp/a; TMP=/root/projects; rm -rf $TMP/x', '/root'), ('(cd /tmp/x); rm -rf site', '/root/projects'),
                ('rm -rf /tmp/x\\/../../root/projects', '/root'), ('rm -rf /tmp/{a,../../root/projects}', '/root'),
                ('find . -name "*.pyc" -o -name "*" -delete', '/root/projects/shop'),
                ('find ~/projects /tmp/x -name "*.pyc" -delete', '/root'), ('find ~/projects -exec /bin/rm -rf {} +', '/root'),
                ('/bin/rm -rf ~/projects/x', '/root'), ("tailscale ssh box 'rm -rf /srv/site'", '/root'),
                ("sshpass -p x ssh box 'rm -rf /srv/site'", '/root'), ('if true; then ssh box "rm -rf /srv/site"; fi', '/root'),
('git checkout -- web/app.css',
                '/root/projects/shop'),
                ('git checkout -- node_modules/../src', '/root/projects/shop'), ('(rm -rf ~/projects/shop)', TMP + '/x')):
            self.assertEqual((T.risky_call('Bash', {'command': cmd}, cwd) or [None])[0], 'delete', cmd)

    def test_sql_that_deletes_waits_wherever_the_database_is(self):
        for cmd in ('psql -h localhost -c "delete from users"',  # (no port, or the one a real server listens on)
                    'psql -hlocalhost -p 5432 -c "delete from users"',
                    'tailscale ssh prod psql -h localhost -p 54322 -c "delete from users"',
                    'psql "host=localhost hostaddr=10.0.0.5 port=54322" -c "drop table users"',
                    'psql "$DATABASE_URL" -c "delete from users"', 'psql -h db.abc.supabase.co -c "drop table users"',
                    'sqlite3 data/usage.db "delete from tasks"', "ssh cloud 'psql -h 127.0.0.1 -c \"delete from users\"'",
                    'psql -h 127.0.0.1 -c "select 1"; psql -h db.example.com -c "delete from users"'):
            self.assertEqual((bash(cmd) or [None])[0], 'delete', cmd)

    def test_inline_code_full_of_backslashes_is_read_at_once(self):
        """An open quote and 26 backslashes took 12 s to read, doubling with each one: a hook that hangs stops the agent."""
        began = time.monotonic()
        self.assertEqual(T._code_commands(['run("' + r'\a' * 26 + ')']), [])
        self.assertLess(time.monotonic() - began, 2)
        self.assertEqual(T._code_commands([r'run(["rm", "-rf", "it\"s"])']), [r'rm -rf it\"s'])


if __name__ == '__main__':
    unittest.main()
