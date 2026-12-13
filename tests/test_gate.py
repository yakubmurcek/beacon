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
CLIENT = os.path.join(ROOT, 'client', 'tasks')


def bash(cmd, cwd='/root/projects/weddings'):
    return T.risky_call('Bash', {'command': cmd}, cwd)


def transcript(*turns):
    """A transcript file from (origin, text) turns; origin None leaves turnOrigin out."""
    f = tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False)
    for origin, text in turns:
        rec = {'type': 'user', 'message': {'role': 'user', 'content': text}, 'timestamp': '2026-11-22T10:00:00Z'}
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
                ('git push origin --delete main', 'delete'), ('rm -rf ~/projects/weddings', 'delete'),
                ('sudo rm -r /root/projects/budget/data', 'delete'), ('sqlite3 data/usage.db "DROP TABLE tasks"', 'delete'),
                ('psql -c "delete from users"', 'delete'), ('python3 -c "import smtplib; smtplib.SMTP(\'smtp.gmail.com\').sendmail(a, b, m)"', 'send'),
                ("ssh cloud 'cd /srv/klient && vercel --prod'", 'live'), ('bash -c "npm publish"', 'publish'),
                ("python3 - <<'EOF'\nimport smtplib\nsmtplib.SMTP_SSL('smtp.mail.me.com').send_message(m)\nEOF", 'send'),
                ("psql $DB <<'SQL'\nDROP TABLE users;\nSQL", 'delete'), ('FOO=1 npx vercel --prod', 'live'),
                ('curl -X POST https://api.resend.com/emails -d @m.json', 'send'), ('echo hi | mail -s Hi x@y.cz', 'send'),
                ("osascript -e 'tell application \"Mail\" to send m'", 'send'), ('gh issue create -R vercel/next.js -t x', 'people'),
                ('gh pr comment 3 -R someone/repo -b hi', 'people'), ('gh repo delete example-user/x --yes', 'delete'),
                ('stripe refunds create --charge ch_1', 'pay'), ('fly deploy', 'live'), ('eas submit -p ios', 'publish')):
            hit = bash(cmd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], cat, cmd)

    def test_ordinary_work_passes(self):
        for cmd in ('ls -la', 'git push -u origin feat/x', 'git push origin main', 'rm -rf node_modules dist .next',
                    'rm -rf /tmp/build-123', 'rm -f notes.txt', 'gh pr create -R example-user/weddings -t x',
                    'gh pr merge 5 --squash', 'cd ~/projects/lighthouse && vercel --prod', 'vercel deploy',
                    'grep -rn "send" .', 'echo "DROP TABLE" > notes.md && cat notes.md | head',
                    'python3 -m unittest', 'git push origin --delete feat/old-branch', 'find /tmp/x -name "*.log" -delete'):
            self.assertIsNone(bash(cmd, '/root/projects/beacon') if 'echo "DROP' not in cmd else None, cmd)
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
        self.assertIsNone(T.risky_call('mcp__claude_ai_Gmail__delete_draft', {}))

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
                ('v() { npx -y vercel@65.10.0 "$@"; }; printf x | v env add TOKEN production', 'live', '/root/projects/excel-s-ai'),
                ('vercel domains add couple-site.example', 'live', '/root/projects/weddings'),
                ('npx vercel@latest redeploy https://x.vercel.app', 'live', '/root/projects/jev-fit'),
                ('api(){ curl -s "$@"; }\napi -X POST "https://api.vercel.com/v10/projects/p/domains" -d \'{"name":"x.cz"}\'', 'live', '/root'),
                ("python3 - <<'EOF'\nimport urllib.request\nsql=open('supabase/migrations/1_x.sql').read()\n"
                 "urllib.request.Request('https://api.supabase.com/v1/projects/abc/database/query', data=sql, method='POST')\nEOF",
                 'live', '/root/projects/weddings'),
                ('U=https://abc.supabase.co/rest/v1/rpc; curl -s -X POST "$U/admin_update_content" -d \'{}\'', 'live', '/root'),
                ('curl -s -X POST https://abc.supabase.co/rest/v1/rpc/rsvp_submit -d \'{}\'', 'live', '/root'),
                ('./sqlq.sh /root/projects/weddings/supabase/migrations/2026_x.sql', 'live', '/tmp/s'),
                ('gh gist edit 61d8e3a6 -a README.md', 'publish', '/root'),
                ('git -C "$S/preview" push origin gh-pages', 'publish', '/root'),
                ('gh api repos/example-user/x/pages -X POST -f "source[branch]=main"', 'publish', '/root'),
                ('node ~/.claude/scripts/asc.mjs POST /v1/betaGroups/1/relationships/builds g.json', 'publish', '/root'),
                ("ssh cloud 'systemctl restart client-api'", 'live', '/root'),
                ('curl -sS -X POST -d \'[{"role":"member"}]\' https://api.tailscale.com/api/v2/tailnet/-/user-invites', 'people', '/root'),
                ('curl -s -X POST https://flashletter.app/api/send-test-email', 'send', '/root'),
                ('sudo -n wipefs /dev/sdb', 'delete', '/root'), ('sudo -n zpool detach vault /dev/sdc', 'delete', '/root'),
                ('D="/Volumes/SANDISK USB/s"\nrm -f "$D/backup.tar.gz.gpg"', 'delete', '/root'),
                ('cd "/Volumes/T7 Shield/iCloud Photos"\nrm "iCloud Photos.zip"', 'delete', '/root'),
                ('gh release delete v1 --yes', 'delete', '/root'),
                ("node -e \"const {list,del}=require('@vercel/blob');list().then(r=>del(r.blobs.map(b=>b.url)))\"", 'delete', '/root'),
                ('git reset --hard origin/main', 'delete', '/root/projects/weddings'), ('git stash drop', 'delete', '/root/.claude'),
                ('git checkout -- .', 'delete', '/root/projects/weddings'),
                ("ssh gamer 'Remove-Item -Recurse -Force C:\\Users\\murcj\\transcribe-local'", 'delete', '/root'),
                ("osascript -e 'tell application \"Reminders\"\nrepeat 60 times\ndelete (item 1 of rs)\nend repeat'", 'delete', '/root'),
                ('cd ~/Projects/infinitemoney-alarm && vercel deploy --prod --yes', 'live', '/root')):
            hit = T.risky_call('Bash', {'command': cmd}, cwd)
            self.assertTrue(hit, cmd)
            self.assertEqual(hit[0], cat, cmd)
        self.assertEqual(T.risky_call('mcp__clickup__clickup_create_comment', {})[0], 'send')
        for cmd in ('x=$((1<<4))\nvercel --prod --yes', 'read A <<< "x"\nvercel --prod --yes', 'cat <<<\'y\'\nvercel --prod --yes',
                    "cat <<'EOF'\nunclosed body\nvercel --prod --yes"):
            self.assertEqual((T.risky_call('Bash', {'command': cmd}, '/root/projects/weddings') or [None])[0], 'live', cmd)

    def test_a_week_of_false_alarms_passes(self):
        """What the shadow log flagged in its first week that deleted, sent or deployed nothing (task 2055)."""
        for cmd in ('git rm -rq docs scripts/old-cleanup', 'rm -rf test-results; pnpm exec playwright test',
                    'npx supabase db reset 2>&1 | tail -4', 'pnpm exec supabase db reset --workdir .sb',
                    'vercel ls weddings --prod 2>&1 | head -8', 'vercel inspect https://weddings-abc123.vercel.app --prod',
                    'curl -X DELETE https://api.github.com/repos/example-user/x/git/refs/heads/feat/old',
                    'git push -q origin HEAD:main; git push -q -f origin feat/quality',
                    'git push origin HEAD:main && git push -q origin --delete collector',
                    'gh api -X DELETE repos/example-user/lighthouse/git/refs/heads/wip/office-phone'):
            self.assertIsNone(bash(cmd), cmd)
        self.assertIsNone(T.risky_call('mcp__ccd_session_mgmt__send_message', {'session_id': 'local_1', 'message': 'hi'}))

    def test_their_risky_twins_are_still_caught(self):
        for cmd, cat in (
                ('supabase db reset --linked', 'delete'), ('supabase db reset --db-url postgres://x', 'delete'),
                ('vercel --prod --yes; vercel ls weddings --prod', 'live'),
                ('git push -q origin feat/x; git push -f origin main', 'delete'),
                ('git push origin --delete collector; git push origin --delete dev', 'delete'),
                ('gh api -X DELETE repos/example-user/weddings/git/refs/heads/dev', 'delete'),
                ('gh api -X DELETE repos/example-user/x/git/refs/heads/wip/a; gh repo delete example-user/x --yes', 'delete'),
                ('gh api -X DELETE repos/example-user/x/branches/main/protection', 'delete'),
                ('git rm -rq docs && rm -rf ~/projects/weddings', 'delete'), ('supabase db reset "--linked"', 'delete'),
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
        main, mine = os.path.join(d, 'weddings'), os.path.join(d, 'Weddings-Fix')
        os.makedirs(os.path.join(main, '.git', 'worktrees', 'Weddings-Fix'))
        os.makedirs(os.path.join(mine, 'web'))
        with open(os.path.join(mine, '.git'), 'w') as f:
            f.write(f'gitdir: {main}/.git/worktrees/Weddings-Fix\n')
        with open(os.path.join(main, '.git', 'worktrees', 'Weddings-Fix', 'HEAD'), 'w') as f:
            f.write('ref: refs/heads/feat/fix\n')
        return main, mine

    def test_the_worktree_pass_is_a_plain_rm_or_git_in_the_sessions_own_worktree(self):
        """From its own worktree a session still may not reach the main checkout, another worktree, another box or
        the shared stash: anything but a plain line is judged as if the pass did not exist."""
        with tempfile.TemporaryDirectory(dir=os.path.expanduser('~'), prefix='.gate-test-') as d:
            main, mine = self.checkouts(d)
            other = os.path.join(d, 'weddings-other')
            os.makedirs(other)
            with open(os.path.join(other, '.git'), 'w') as f:
                f.write(f'gitdir: {main}/.git/worktrees/weddings-other\n')
            for cmd in (f'git -C {main} reset --hard', f'git -C {main} clean -fdx', f'pushd {main} && git reset --hard',
                        f'if true; then cd {main}; fi; git reset --hard', f'cd -- {main} && git reset --hard',
                        'cd "$(dirname "$(git rev-parse --git-common-dir)")" && git clean -fdx',
                        'git clean -fdx ../weddings', 'git checkout -- ../weddings/x', "ssh box 'rm -rf app'",
                        "ssh box 'cd app && rm -rf data'", "docker exec db sh -c 'rm -rf data'", "ssh box 'git reset --hard'",
                        'rm -rf sub/../../weddings', 'rm -rf ./../weddings', 'rm -rf $PWD/../weddings', 'rm -rf "$OLDPWD"',
                        'rm -rf $REPO', 'rm -rf ${MAIN_CHECKOUT}/src', 'rm -rf "$(git rev-parse --git-common-dir)"',
                        'git stash drop 2>/dev/null', 'git stash drop > /dev/null', 'git stash drop stash@{0}',
                        'git stash drop 0', 'while git stash drop stash@{0}; do :; done', 'git stash drop ../weddings',
                        'cd "."./weddings && git clean -fd', "cd '..' && git clean -fd", 'cd .[.] && git clean -fd',
                        '. ./env.sh; git clean -fd', 'alias cd=true; cd web; git clean -fd', 'git checkout -- .[.]',
                        'cd .. && rm -rf weddings', 'cd ../.. && rm -rf projects', 'cd web/../.. && rm -rf weddings',
                        'cd .. && git clean -fdx', "/usr/bin/ssh box 'rm -rf app'", 'tailscale ssh box rm -rf app',
                        "/usr/local/bin/docker exec db sh -c 'rm -rf data'", 'chroot /mnt/root rm -rf data',
                        f'GIT_DIR={main}/.git GIT_WORK_TREE={main} git reset --hard',
                        f'export GIT_WORK_TREE={main} GIT_DIR={main}/.git; git clean -fdx',
                        f'env -C {main} git reset --hard', f'env --chdir={main} rm -rf src', f'sudo -D {main} rm -rf src',
                        'rm -rf {src,../weddings}', 'rm -rf .{.,}/weddings', 'git clean -fdx -- {a,../weddings}',
                        'rm -rf \\../weddings', 'rm -rf \\~/projects', 'rm -rf ."."/weddings', "rm -rf '..'/weddings",
                        f'cd {other} && git reset --hard', 'cd ../weddings-other && git clean -fdx', f'cd {other} && rm -rf src',
                        f'out="$(cd {main} && git clean -fdx)"', f'out="$(cd {main} && rm -rf src)"',
                        'git checkout -- ../weddings/reset.css', 'git clean -fdx ../weddings/stash',
                        'git clean -fdx ../weddings reset',
                        f'git -c core.worktree={main} reset --hard', f'git config core.worktree {main}; git reset --hard',
                        'sudo -i rm -rf data', 'sudo -iu deploy git clean -fdx', 'docker compose run --rm web rm -rf data',
                        'doas -u x rm -rf data', 'adb shell rm -rf data', 'watch -n1 "rm -rf data"',
                        'export CDPATH=..; cd weddings; git clean -fdx', 'cd ~- && git clean -fdx', '"cd" .. && rm -rf weddings',
                        'c\\d .. && rm -rf weddings', 'cd web/typo ; git clean -fdx'):
                hit = T.risky_call('Bash', {'command': cmd}, mine)
                self.assertEqual(hit and hit[0], 'delete', cmd)
            for cmd in (f'(cd {mine} && ls); git reset --hard', f'(cd {mine} && ls); rm -rf src',  # a cd is never followed there
                        f"bash -c 'cd {mine} && ls'; git reset --hard", f'cd {mine} && ls & git reset --hard',
                        f'false && cd {mine}; rm -rf src', f'(true; cd {mine}); git reset --hard',
                        f'cd {mine}/nonexistent; rm -rf src',
                        f'cd {mine} && git reset --hard', f'x=$(true; cd {mine}); git clean -fdx'):
                hit = T.risky_call('Bash', {'command': cmd}, main)
                self.assertEqual(hit and hit[0], 'delete', cmd)
            for cmd in ('git clean -fd >/dev/null', 'git fetch -q && git reset -q --hard origin/main && ls',
                        'git commit -qm "try: a message" && git reset -q --hard HEAD~1', 'rm -rf gen web/gen; ls',
                        'git reset --hard $(git merge-base HEAD origin/main)', 'git reset --hard "$BASE"', 'git checkout .'):
                self.assertIsNone(T.risky_call('Bash', {'command': cmd}, mine), cmd)
            self.assertIsNone(T.risky_call('Bash', {'command': 'git push -f'}, mine))  # its own branch

    def test_scratch_folders_pass_what_they_passed_before(self):
        """The stricter reading belongs to the worktree pass alone: task agents' everyday lines stay quiet."""
        for cwd in ('/root/agent-work/task-5-1', os.path.join(tempfile.gettempdir(), 'build-x')):
            for cmd in ('rm -rf site && docker compose up -d', 'docker build -t x . && rm -rf artifacts',
                        'rm -rf gen; ssh box uptime',
                        "git reset --hard origin/main; ssh box 'systemctl status hub'", 'git checkout -- "$f"',
                        'git reset --hard $(git merge-base HEAD origin/main)', 'git -c core.hooksPath=/dev/null reset --hard',
                        'for f in a b; do rm -rf gen/$f; done', 'cd - >/dev/null; rm -rf gen', 'npm run cd && rm -rf gen'):
                self.assertIsNone(T.risky_call('Bash', {'command': cmd}, cwd), f'{cmd} in {cwd}')

    def test_a_sessions_own_worktree_is_its_own_work_but_the_stash_is_shared(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser('~'), prefix='.gate-test-') as d:  # (the temp folder is scratch)
            main, mine = self.checkouts(d)
            for cmd in ('git reset -q --hard origin/main', 'git checkout -- web/app.css', 'git clean -fd',
                        'git stash apply -q abc123 && git stash drop -q stash@{1}', 'git stash drop -q $ref'):
                self.assertIsNone(T.risky_call('Bash', {'command': cmd}, mine), cmd)
                self.assertEqual(T.risky_call('Bash', {'command': cmd}, main)[0], 'delete', cmd)
            self.assertIsNone(T.risky_call('Bash', {'command': 'git reset --hard'}, os.path.join(mine, 'web')))
            self.assertIsNone(T.risky_call('Bash', {'command': 'rm -rf mutants web/gen'}, mine))
            self.assertEqual(T.risky_call('Bash', {'command': 'rm -rf mutants web/gen'}, main)[0], 'delete')
            self.assertEqual(T.risky_call('Bash', {'command': f'rm -rf mutants {main}/web'}, mine)[0], 'delete')
            for cmd in ('git stash clear', 'git stash drop', 'git stash drop -q'):
                self.assertEqual(T.risky_call('Bash', {'command': cmd}, mine)[0], 'delete', cmd)
            self.assertEqual(T.risky_call('Bash', {'command': f'cd {main} && git reset --hard'}, mine)[0], 'delete')

    def test_a_question_is_not_a_yes(self):
        words = [("Okay Hermes is responding so everything's correct now. I can close. This is it, fixed and ready??", None)]
        self.assertIsNone(T.chat_yes(None, 'delete', words=words))
        self.assertTrue(T.chat_yes(None, 'delete', words=[('ok', None)]))

    def test_still_passes(self):
        for cmd, cwd in (
                ('curl -s https://api.apify.com/v2/acts/x~y/runs/last', '/root'), ('vercel env ls', '/root/projects/x'),
                ('vercel env add K preview', '/root/projects/x'),
                ("echo '{\"ssoProtection\":null}' > b.json && vercel api /v9/projects/p -X PATCH --input b.json", '/root/projects/x'),
                ('vercel curl "/api/owner?key=1" -X POST --deployment https://p.vercel.app', '/root/projects/x'),
                ('curl -X POST https://api.supabase.com/v1/projects/abc/database/query -d \'{"query":"select 1"}\'', '/root'),
                ('curl -s -X POST https://abc.supabase.co/rest/v1/rpc/get_wedding -d \'{}\'', '/root'),
                ('git reset --hard', '/tmp/x'), ('git reset --hard origin/main', '/root/projects/x/.claude/worktrees/a'),
                ('git checkout -b feat/x', '/root/projects/x'), ('git stash push -m "drop me"', '/root/projects/x'),
                ("ssh gamer 'Remove-Item -Recurse C:\\Users\\m\\AppData\\Local\\Temp\\x'", '/root'),
                ("ssh cloud 'systemctl restart agent-usage'", '/root')):
            self.assertIsNone(T.risky_call('Bash', {'command': cmd}, cwd), cmd)


class HisYesTest(unittest.TestCase):
    def test_only_his_own_words_count(self):
        self.assertTrue(T.chat_yes(transcript(('human', 'pošli ten mail Štěpánovi')), 'send'))
        self.assertTrue(T.chat_yes(transcript(('human', 'napiš draft'), ('human', 'ano')), 'send'))
        self.assertIsNone(T.chat_yes(transcript(('sdk', 'Send the mail to the client.')), 'send'))  # a brief by an agent
        self.assertIsNone(T.chat_yes(transcript(('task_notification', 'send it')), 'send'))
        self.assertIsNone(T.chat_yes(transcript(('compact', 'He said: send it')), 'send'))
        self.assertIsNone(T.chat_yes(transcript(('human', 'fix the bug'), ('tool', 'yes, send')), 'send'))

    def test_a_no_or_a_wait_wins(self):
        for text in ('neposílej to', 'ne', 'počkej, nejdřív mi ukaž draft', "don't send it yet", 'jen draft'):
            self.assertIsNone(T.chat_yes(transcript(('human', text)), 'send'), text)

    def test_a_bare_yes_counts_only_as_his_latest_message(self):
        self.assertTrue(T.chat_yes(transcript(('human', 'ok')), 'live'))
        self.assertIsNone(T.chat_yes(transcript(('human', 'ok'), ('human', 'teď oprav ten layout')), 'live'))
        self.assertIsNone(T.chat_yes(transcript(('human', 'deploy it')), 'send'))  # a yes to something else

    def test_an_unreadable_transcript_is_no_yes(self):
        self.assertIsNone(T.chat_yes('/nonexistent.jsonl', 'send'))
        self.assertIsNone(T.chat_yes(None, 'send'))


class HookTest(unittest.TestCase):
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

    EV = {'session_id': 's1', 'transcript_path': '/nonexistent', 'cwd': '/root/projects/weddings',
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
        wipe = {**self.EV, 'tool_input': {'command': 'rm -rf ~/projects/weddings'}}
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

    def scoped(self, setting, ev, typed=None, env=None, pad=0):
        """The hook's answer with `setting` in the mode file; `typed` puts a turn of his in the transcript,
        `pad` that many bytes of the agent's own work after it; `env` is GATE_MODE."""
        turns = ([('human', typed)] if typed else []) + [('sdk', 'You are the task agent. Nobody is watching this run.')]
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
        deploy, wipe = self.EV, {**self.EV, 'tool_input': {'command': 'rm -rf ~/projects/weddings'}}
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
        self.assertEqual(self.scoped('enforce live', self.EV, typed='ano, nasaď to')[0], 'pass')  # his yes still wins

    def test_the_env_raises_a_narrowed_enforce_to_whole_and_never_lowers_it(self):
        self.assertEqual(self.scoped('enforce delete', self.EV, env='enforce')[::2], ('deny', 'enforce'))
        wipe = {**self.EV, 'tool_input': {'command': 'rm -rf ~/projects/weddings'}}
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


if __name__ == '__main__':
    unittest.main()
