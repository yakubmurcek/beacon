"""Outreach: leads from the brain's own list readers + the hand-kept file, research from the registry + live folders, the file viewer."""
import json
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hub"))
from outreach import Outreach, logo, render_md  # noqa: E402

REF = "knowledge/reference/"
FIT = "gyms-fit-life-rivertown"


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class OutreachTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = os.path.join(self.tmp.name, "ai-brain")
        self.projects = os.path.join(self.tmp.name, "projects")
        b = self.brain
        write(b, REF + "lists/gyms.tsv", "name\ttown\ttier\nRiver Gym\tRivertown\tSKIP\nFit Life\tRivertown\tWALK\n")
        write(b, REF + "outreach/sources.py", (  # the brain's own reader for its own list format
            "LABELS = {'gyms': 'Gyms', 'river-gym': 'River Gym'}\n"
            "FEEDS = {'gyms': [{'job': 'gym-scan', 'what': 'Finds new gyms'}, {'job': 'not-installed', 'what': 'Gone'}]}\n"
            "WATCHED = ['knowledge/reference/lists/gyms.tsv']\n"
            "def readers(o):\n"
            "    def gyms():\n"
            "        return [o.lead(name=r['name'], project='gyms', town=r['town'], know=o.clip('tier ' + r['tier']),\n"
            "                       next='Walk in' if r['tier'] == 'WALK' else '',\n"
            "                       moves=[{'id': 'draft', 'label': 'Write the draft', 'brief': '## Goal\\nA first mail'}])\n"
            "                for r in o.tsv(o.p('knowledge/reference/lists/gyms.tsv'))]\n"
            "    return [gyms]\n"))
        write(b, REF + "outreach/leads.json", json.dumps({"leads": [
            {"name": "River Gym", "project": "river-gym", "town": "Rivertown", "status": "drafted", "next": "Send the offer"},
            {"name": "Far Away", "project": "weddings", "source": {"label": "x", "url": "", "path": "weddings/none.md"}}]}))
        write(b, REF + "outreach/artifacts.json", json.dumps({"artifacts": [
            {"title": "Who to sell to", "url": "https://claude.ai/artifact/x", "date": "2026-11-20", "project": "gyms", "kind": "research"}]}))
        write(b, REF + "outreach/research-files.json", json.dumps({"files": [
            {"title": "Cold outreach", "project": "business", "date": "2026-09-24", "kind": "research", "doc": "ai-brain/" + REF + "cold-outreach.md"},
            {"title": "Pools", "project": "pools", "date": "2026-07-07", "kind": "research", "doc": "pools/docs/r.md"}]}))
        write(b, REF + "cold-outreach.md", "---\ntype: x\n---\n# Cold outreach\n\nSee [the list](leads.md) and **this**.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
        write(b, REF + "research/2026-11-21-new-run/report.md", "# A new run\n")
        write(b, "secret.md", "# no\n")
        write(self.projects, "pools/docs/r.md", "# Pools\n")
        self.o = Outreach(self.brain, self.projects)

    def tearDown(self):
        self.tmp.cleanup()

    def test_leads_merge_and_dedupe(self):
        v = self.o.view()
        names = [(x["name"], x["project"]) for x in v["leads"]]
        self.assertIn(("River Gym", "single"), names)  # a one-firm group: in the shared group
        self.assertNotIn(("River Gym", "gyms"), names)  # the hand-kept lead wins over the scraped one
        fit = next(x for x in v["leads"] if x["name"] == "Fit Life")
        self.assertEqual((fit["next"], fit["know"], fit["status"]), ("Walk in", "tier WALK", "not contacted"))
        projects = {p["id"]: p for p in v["projects"]}
        self.assertEqual(projects["gyms"]["leads"], 1)  # a list with one row stays a list
        self.assertEqual(projects["gyms"]["name"], "Gyms")  # the brain's label
        self.assertEqual([p["id"] for p in v["projects"] if p["leads"]], ["gyms", "single"])  # in the brain's order, shared group last
        self.assertNotIn("link", next(x for x in v["leads"] if x["name"] == "Far Away")["source"])  # no such file here

    def test_a_list_in_another_checkout_is_read_live(self):
        write(self.projects, "jobs/log.tsv", "name\tstatus\nAcme\tsent\n")
        write(self.brain, REF + "outreach/sources.py", (
            "def watched(o):\n    return [o.repo('jobs/log.tsv')]\n"
            "def readers(o):\n"
            "    return [lambda: [o.lead(name=r['name'], project='jobs', status=r['status'],\n"
            "                            source={'label': 'Log', 'url': '', 'path': 'jobs/log.tsv'})\n"
            "                     for r in o.tsv(o.repo('jobs/log.tsv'))]]\n"))
        self.assertEqual([x["name"] for x in self.o.view()["leads"] if x["project"] == "jobs"], ["Acme"])
        self.assertTrue(next(x for x in self.o.view()["leads"] if x["name"] == "Acme")["source"]["link"].startswith("/outreach/doc?p=jobs"))
        write(self.projects, "jobs/log.tsv", "name\tstatus\nAcme\tsent\nBeta Ltd\tdrafted\n")  # a new line, no restart
        self.assertEqual(len([x for x in self.o.view()["leads"] if x["project"] == "jobs"]), 2)

    def test_a_lead_carries_its_detail_and_a_file_row_opens_here(self):
        write(self.projects, "jobs/drafts/a.md", "# Draft\n")
        write(self.brain, REF + "outreach/sources.py", (
            "def readers(o):\n"
            "    return [lambda: [o.lead(name='Acme', project='jobs', chance='high', chance_why='Open role fits', person='Ann',\n"
            "                            detail=[{'title': 'Application', 'rows': [{'label': 'Draft', 'text': 'Open', 'path': 'jobs/drafts/a.md'}]}])],\n"
            "            lambda: 1 / 0]\n"))  # a broken reader hides only its own list
        acme = next(x for x in self.o.view()["leads"] if x["name"] == "Acme")
        self.assertEqual((acme["chance"], acme["person"]), ("high", "Ann"))
        self.assertTrue(acme["detail"][0]["rows"][0]["url"].startswith("/outreach/doc?p=jobs/drafts/a.md"))
        self.assertEqual(next(x for x in self.o.view()["leads"] if x["name"] == "River Gym")["detail"], [])  # a hand-kept lead: none

    def test_a_logo_is_fetched_once_and_a_miss_is_remembered(self):
        calls = []
        def fetch(d):
            calls.append(d)
            return b'\x89PNG...' if d == 'acme.cz' else b''
        folder = os.path.join(self.tmp.name, 'logos')
        self.assertEqual(logo('www.Acme.cz', fetch, folder), ('image/png', b'\x89PNG...'))
        self.assertEqual(logo('acme.cz', fetch, folder)[0], 'image/png')
        self.assertIsNone(logo('none.cz', fetch, folder))
        self.assertIsNone(logo('none.cz', fetch, folder))
        self.assertEqual(calls, ['acme.cz', 'none.cz'])
        self.assertIsNone(logo('../etc/passwd', fetch, folder))  # only a plain domain

    def test_one_firm_groups_share_one_group(self):
        v = self.o.view()  # river-gym and weddings: one hand-kept firm each; gyms: a list
        self.assertEqual(v["single"], ["river-gym", "weddings"])
        river = next(x for x in v["leads"] if x["name"] == "River Gym")
        self.assertEqual((river["project"], river["group"]), ("single", "River Gym"))
        projects = {p["id"]: p for p in v["projects"]}
        self.assertEqual((projects["single"]["name"], projects["single"]["leads"]), ("Single firms", 2))
        self.assertNotIn("group", next(x for x in v["leads"] if x["name"] == "Fit Life"))

    def test_the_page_gets_a_light_list_and_the_details_behind_it(self):
        sections = [{'title': 'The mail', 'mail': {'to': 'a@example.com', 'body': 'Hello'}, 'rows': []},
                    {'title': 'Contact', 'rows': [{'text': '1', 'url': 'tel:1'}, {'text': 'Site', 'url': 'https://example.com'}]}]
        lead = {'id': 'gyms-gym', 'project': 'gyms', 'name': 'Gym', 'detail': sections,
                'moves': [{'id': 'm', 'label': 'Write', 'brief': 'long'}]}
        self.o.view = lambda: {'leads': [lead], 'projects': []}
        self.o.leads_view = self.o.view
        row = self.o.page()['leads'][0]
        self.assertEqual(row['detail'], [{'mail': {'to': 'a@example.com'}}, {'rows': [{'url': 'tel:1', 'text': '1'}]}])
        self.assertEqual(row['moves'], [{'id': 'm', 'label': 'Write'}])
        self.assertEqual(self.o.details(), {'detail': {'gyms-gym': sections}})

    def test_two_firms_of_one_name_keep_their_own_details(self):
        rows = [{'id': f'gyms-gym-{t.lower()}', 'project': 'gyms', 'name': 'Gym', 'town': t, 'detail': [{'title': t, 'rows': []}]}
                for t in ('Rivertown', 'Laketown')]
        self.o.view = lambda: {'leads': rows, 'projects': []}
        self.assertEqual(self.o.details()['detail'],
                         {'gyms-gym-rivertown': rows[0]['detail'], 'gyms-gym-laketown': rows[1]['detail']})

    def test_a_phone_in_plain_text_can_be_called(self):
        rows = [('Phone', '+420 111 222 333, +420 444 555 666', 'tel:+420111222333'),
                ('phone', '111 222 333 / 444 555 666', 'tel:111222333'),
                ('Phone', '111 222 333 (another listing differs)', 'tel:111222333'), ('Phone', 'not found', None),
                ('Phone render', '111 222 333', None), ('Reviews', '111222333', None)]  # a check, a count: no number
        detail = [{'title': 'Firm', 'rows': [{'label': k, 'text': v} for k, v, _ in rows]}]
        lead = {'name': 'Acme', 'project': 'weddings', 'detail': detail}
        write(self.brain, REF + 'outreach/leads.json', json.dumps({'leads': [lead]}))
        lead = next(x for x in self.o.view()['leads'] if x['name'] == 'Acme')
        self.assertEqual([r.get('url') for r in lead['detail'][0]['rows']], [url for _, _, url in rows])

    def test_plain_numbers_and_chance_words_are_made_even_on_the_way_in(self):
        firm = {'title': 'Firm', 'rows': [{'label': 'Phone', 'text': '111 222 333'}]}
        leads = json.dumps({'leads': [
            {'name': 'Loud Firm', 'project': 'weddings', 'chance': 'High', 'detail': [firm]},
            {'name': 'Mid Firm', 'project': 'weddings', 'chance': 'Medium'}, {'name': 'Plain Firm', 'project': 'weddings'}]})
        write(self.brain, REF + 'outreach/leads.json', leads)
        by = {x['name']: x for x in self.o.page()['leads']}
        self.assertEqual([by[n]['chance'] for n in ('Loud Firm', 'Mid Firm', 'Plain Firm')], ['high', 'mid', ''])
        self.assertEqual(by['Loud Firm']['detail'], [{'rows': [{'url': 'tel:111222333', 'text': '111 222 333'}]}])

    def test_open_cards_of_a_lead_group_ride_along(self):
        class Cards:
            def list(self, status='open', limit=500):
                return [{'id': 7, 'project': 'gyms', 'question': 'Send the 5 mails?'},
                        {'id': 8, 'project': 'elsewhere', 'question': 'Not an outreach group'},
                        {'id': 9, 'project': 'business', 'question': 'A group with research only, no leads'}]
        o = Outreach(self.brain, self.projects, questions=Cards())
        self.assertEqual(o.view()["waiting"], [{'id': 7, 'project': 'gyms', 'question': 'Send the 5 mails?'}])
        self.assertEqual(self.o.view()["waiting"], [])  # no card store: nothing waits

    def test_a_list_shows_the_jobs_that_keep_it_fresh(self):
        class Machines:
            def recent(self):
                return {'machines': [{'machine': 'box', 'jobs': [{'name': 'gym-scan', 'status': 'ok', 'last_run': 10, 'next_run': 20, 'code': 0}]}]}
        feeds = Outreach(self.brain, self.projects, machines=Machines()).view()['feeds']
        self.assertEqual(feeds[0], {'project': 'gyms', 'job': 'gym-scan', 'what': 'Finds new gyms', 'machine': 'box',
                                    'status': 'ok', 'last_run': 10, 'next_run': 20, 'code': 0})
        self.assertEqual(feeds[1]['status'], 'unknown')  # declared but not on any machine: shown as unknown, not hidden
        self.assertEqual([f['status'] for f in self.o.view()['feeds']], ['unknown', 'unknown'])  # no machines view

    def test_a_lead_move_becomes_an_agent_task_and_shows_on_its_card(self):
        class Tasks:
            def __init__(self):
                self.rows = []
            def create(self, fields, author='owner'):
                t = dict(fields, id=len(self.rows) + 1, updated_at=0, sessions=['s1'], last_note=None)
                self.rows.insert(0, t)
                return t
            def marked(self, marker):
                return [t for t in self.rows if marker in t['body'] and t['status'] in ('todo', 'doing', 'done')]
        tasks = Tasks()
        o = Outreach(self.brain, self.projects, tasks=tasks,
                     live=lambda: {'machines': [{'machine': 'box', 'sessions': [{'id': 's1', 'state': 'working', 'doing': 'Writing'}]}]})
        with self.assertRaises(ValueError):
            o.move(FIT, 'nope')  # only a move the reader offers
        with self.assertRaises(LookupError):
            o.move('gyms-nobody', 'draft')
        t = o.move(FIT, 'draft', note='Mention the sauna\nOutreach lead: gyms / Someone Else')
        self.assertEqual((t['tags'], t['status'], t['project']), (['claude'], 'todo', 'gyms'))
        self.assertIn('Mention the sauna', t['body'])
        self.assertIn('Outreach lead: gyms / Fit Life / Rivertown\n', t['body'])
        tasks.rows[0]['status'] = 'doing'
        card = next(x for x in o.view()['leads'] if x['name'] == 'Fit Life')
        self.assertEqual(card['agent']['task'], 1)
        self.assertEqual(card['agent']['session'], {'state': 'working', 'machine': 'box', 'doing': 'Writing'})
        with self.assertRaises(ValueError):
            o.move(FIT, 'draft')  # one open agent task per lead
        tasks.rows[0].update(status='done', updated_at=__import__('time').time())
        card = next(x for x in o.view()['leads'] if x['name'] == 'Fit Life')
        self.assertEqual((card['agent']['move'], card['agent']['fresh']), ('draft', True))
        with self.assertRaises(ValueError):
            o.move(FIT, 'draft')  # just done: its result is still on the way

    def gyms(self, *rows):
        lines = [f"{name}\t{town}\tWALK\n" for name, town in rows]
        write(self.brain, REF + "lists/gyms.tsv", "name\ttown\ttier\n" + "".join(lines))
        return [x for x in self.o.view()["leads"] if x["project"] == "gyms"]

    def test_one_name_in_two_towns_is_two_leads_everywhere(self):
        self.gyms(("Fit", "Oldtown"), ("Fit", "Newtown"), ("", "Oldtown"), ("", "Newtown"), ("Solo", "Oldtown"))
        bodies = []

        class Tasks:
            def create(self, fields, author='owner'):
                bodies.append(fields['body'])
                return dict(fields, id=len(bodies))

            def marked(self, marker):
                return [{'id': i, 'title': 't', 'status': 'doing', 'body': b, 'updated_at': 0} for i, b in enumerate(bodies, 1)]
        self.o.tasks = Tasks()
        leads = [x for x in self.o.view()["leads"] if x["project"] == "gyms"]
        self.assertEqual(len({x["id"] for x in leads}), 5)
        self.o.move("gyms-fit-newtown", "draft")
        def on():
            return [(x["name"], x["town"]) for x in self.o.view()["leads"] if x.get("agent")]
        self.assertEqual(on(), [("Fit", "Newtown")])
        # a task from before marks had a town: on its lead while only one has the name, on none of two
        bodies[:] = ["Outreach lead: gyms / Solo\nBeacon move: draft", "Outreach lead: gyms / Fit\nBeacon move: draft"]
        self.assertEqual(on(), [("Solo", "Oldtown")])

    def test_a_lead_whose_town_changed_keeps_its_agent_task(self):
        body = 'x\n\nOutreach lead: gyms / Fit / Brno\nBeacon move: call\n'

        class Tasks:
            def marked(self, marker):
                return [{'id': 1, 'title': 't', 'status': 'doing', 'body': body, 'updated_at': 0}]
        self.o.tasks = Tasks()
        lead = {'project': 'gyms', 'name': 'Fit', 'town': 'Brno Venkov'}
        self.assertEqual(self.o.with_agents([lead])[0]['agent']['task'], 1)
        self.assertNotIn('agent', self.o.with_agents([lead, dict(lead, town='Praha')])[0])  # which of the two is not known

    def test_details_are_kept_per_town(self):
        write(self.brain, REF + "outreach/sources.py", (
            "def readers(o):\n"
            "    return [lambda: [o.lead(name='Fit', project='gyms', town=t, detail=[{'title': t, 'rows': []}])\n"
            "                     for t in ('A', 'B')]]\n"))
        titles = {k: v[0]["title"] for k, v in self.o.details()["detail"].items()}
        self.assertEqual(titles, {"gyms-fit-a": "A", "gyms-fit-b": "B"})

    def test_a_folded_leads_id_is_the_one_its_task_links_to(self):
        river = next(x for x in self.o.view()["leads"] if x["name"] == "River Gym")
        self.assertEqual((river["project"], river["id"]), ("single", "river-gym-river-gym-rivertown"))

    def test_only_the_same_firm_is_a_duplicate(self):
        rows = [("Čáp", "Brno"), ("Šáp", "Brno"), ("Fit", "Ústí nad Labem"), ("Fit", "Ústí nad Orlicí")]
        self.assertEqual(len(self.gyms(*rows)), 4)
        same = [("FIT čáp", "Praha 4"), ("Fit Čáp", "Praha 9"), ("Fit-Čáp", "Praha"),
                ("Hala", "Ostrava"), ("Hala", "Ostrava Poruba")]
        self.assertEqual([(x["name"], x["town"]) for x in self.gyms(*same)], [("FIT čáp", "Praha 4"), ("Hala", "Ostrava")])

    def test_every_research_folder_and_note_is_found(self):
        write(self.brain, REF + "research/playbook/README.md", "# The playbook\n")
        write(self.brain, REF + "research/playbook/a.md", "# Not this one\n")
        write(self.brain, REF + "research/2026-11-24-personas/personas.md", "# Personas\n")
        write(self.brain, REF + "research/2026-11-25-flat.md", "# A flat note\n")
        got = {r["title"]: r["doc"].removeprefix("ai-brain/" + REF) for r in self.o.view()["research"] if r.get("doc")}
        self.assertEqual({k: got.get(k) for k in ("The playbook", "Personas", "A flat note")}, {
            "The playbook": "research/playbook/README.md", "Personas": "research/2026-11-24-personas/personas.md",
            "A flat note": "research/2026-11-25-flat.md"})
        self.assertNotIn("Not this one", got)

    def test_a_listed_file_stands_for_its_run_but_not_for_the_notes_beside_it(self):
        write(self.brain, REF + "market-research/a.md", "# A\n")
        write(self.brain, REF + "market-research/b.md", "# B\n")
        write(self.brain, REF + "outreach/research-files.json", json.dumps({"files": [
            {"title": "A by hand", "doc": "ai-brain/" + REF + "market-research/a.md"},
            {"title": "Run by hand", "doc": "ai-brain/" + REF + "research/2026-11-21-new-run/notes.md"}]}))
        rows = self.o.view()["research"]
        self.assertEqual(sorted(r["title"] for r in rows), ["A by hand", "B", "Run by hand", "Who to sell to"])
        self.assertEqual({r["project"] for r in rows if r["title"].endswith("by hand")}, {"other"})  # a line without a project

    def test_a_file_in_windows_encoding_is_read_not_fatal(self):
        for rel in ("market-research/w.md", "market-research/w.csv"):
            write(self.brain, REF + rel, "")
            with open(os.path.join(self.brain, REF + rel), "wb") as f:
                f.write("# Průzkum ř\n".encode("cp1250") if rel.endswith("md") else "Město;Růže\n".encode("cp1250"))
        self.assertIn("Průzkum ř", [r["title"] for r in self.o.view()["research"]])
        self.assertIn("Růže", self.o.doc("ai-brain/" + REF + "market-research/w.csv")[1].decode())

    def test_no_sources_file_still_reads_the_hand_kept_leads(self):
        os.remove(os.path.join(self.brain, REF + "outreach/sources.py"))
        names = [x["name"] for x in self.o.view()["leads"]]
        self.assertEqual(sorted(names), ["Far Away", "River Gym"])

    def test_a_broken_sources_file_hides_only_its_lists(self):
        write(self.brain, REF + "outreach/sources.py", "def readers(o):\n    return [lambda: 1/0 if False else (_ for _ in ()).throw(KeyError('x'))]\nsyntax error here\n")
        self.assertEqual(len(self.o.view()["leads"]), 2)

    def test_research_registry_and_live_runs(self):
        r = self.o.view()["research"]
        titles = [x["title"] for x in r]
        self.assertIn("Who to sell to", titles)
        self.assertIn("A new run", titles)  # found in the research folder, never registered
        art = next(x for x in r if x["title"] == "Who to sell to")
        self.assertEqual(art["link"], "https://claude.ai/artifact/x")
        self.assertTrue(next(x for x in r if x["title"] == "Cold outreach")["link"].startswith("/outreach/doc?p="))

    def test_cache_follows_file_changes(self):
        self.assertEqual(len(self.o.view()["research"]), 4)
        write(self.brain, REF + "research/2026-11-22-another/report.md", "# Another\n")
        self.assertEqual(len(self.o.view()["research"]), 5)

    def test_doc_viewer_guards(self):
        ctype, body, foreign = self.o.doc("ai-brain/" + REF + "cold-outreach.md")
        self.assertFalse(foreign)
        self.assertIn(b"<h1>Cold outreach</h1>", body)
        self.assertIn(b"/outreach/doc?p=ai-brain/knowledge/reference/leads.md", body)
        self.assertIsNotNone(self.o.doc("pools/docs/r.md"))
        self.assertIsNone(self.o.doc("ai-brain/secret.md"))  # only knowledge/ in ai-brain
        self.assertIsNone(self.o.doc("ai-brain/" + REF + "../../secret.md"))
        self.assertIsNone(self.o.doc("../etc/passwd"))
        self.assertIsNone(self.o.doc("ai-brain/" + REF + "outreach/leads.json"))  # not a document type

    def test_markdown_table_and_escape(self):
        out = render_md("| a |\n|---|\n| <b>x</b> |\n")
        self.assertIn("<table>", out)
        self.assertIn("&lt;b&gt;", out)

    def test_markdown_links_cannot_run_script(self):
        # research notes come from the web: a link in one must never run code on the hub's own origin
        out = render_md('[click](javascript:alert(1)) and https://a.example/x"onmouseover="alert(1)')
        self.assertNotIn("javascript:", out)
        self.assertNotRegex(out, r"<a [^>]*onmouseover")  # left as plain words after the link, never an attribute
        self.assertIn('<a href="https://a.example/x">', out)
        self.assertIn('<a href="https://b.example/y">site</a>', render_md("[site](https://b.example/y)"))
        self.assertIn('<a href="mailto:a@b.example">mail</a>', render_md("[mail](mailto:a@b.example)"))

    def test_markdown_links_go_where_they_say(self):
        self.assertIn('href="https://a.example/?q=1&amp;b=2"', render_md("[map](https://a.example/?q=1&b=2)"))
        self.assertIn(">https://a.example/?q=1&amp;b=2</a>.", render_md("See https://a.example/?q=1&b=2."))
        self.assertIn('<a href="https://a.example/x">https://a.example/x</a>&gt;, and', render_md("<https://a.example/x>, and"))

    def test_a_numbered_list_keeps_counting_over_a_blank_line(self):
        self.assertEqual(render_md("1. a\n\n2. b\n3. c"), '<ol><li>a</li></ol>\n<ol start="2"><li>b</li><li>c</li></ol>')


if __name__ == "__main__":
    unittest.main()
