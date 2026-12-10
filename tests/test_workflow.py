import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import app
import memory
import workflow

URL='https://www.linkedin.com/messaging/thread/planning/'

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=memory.DB;memory.DB=Path(self.tmp.name)/'memory.sqlite3'
        self.client=app.app.test_client()
    def tearDown(self):
        memory.DB=self.old;self.tmp.cleanup()
    def lead(self, text="I'll send the details tomorrow", day='2026-01-31T14:00:00+00:00', direction='outbound'):
        return memory.observe(URL,'Alex Morgan',[dict(text=text,date=day,direction=direction,sender='You' if direction=='outbound' else 'Alex Morgan')])
    def change(self, **kwargs):
        return self.client.post('/api/memory/workflow',json=dict(url=URL,**kwargs))
    def view(self):
        return self.client.get('/api/memory/workspace').get_json()['leads'][URL]

    def test_fast_review_and_nurture_protections(self):
        self.lead('Hello Alex')
        data=dict(names='Alex',urls=URL,openers=[['Hi [Name]']],followups=[['Following up [Name]']],fast_live_check=True)
        row=workflow.review_rows(data)[0]
        self.assertEqual(row['kind'],'follow-up');self.assertTrue(row['eligible'])
        review=self.client.post('/api/memory/review',json=data).get_json()
        with self.assertRaises(ValueError):
            workflow.validate_review(dict(data,fast_live_check=False,review_id=review['review_id']))
        self.change(action='stage',stage='Nurture')
        self.assertFalse(workflow.review_rows(data)[0]['eligible'])
        self.change(action='stage',stage='Conversation started')
        self.lead('Thanks!',direction='inbound')
        for enabled in (True,False):
            row=workflow.review_rows(dict(data,fast_live_check=enabled))[0]
            self.assertFalse(row['eligible']);self.assertEqual(row['status'],'replied')

    def test_automatic_stage_and_attention_dates(self):
        self.lead('Thanks',day='2026-09-20T10:30:00+00:00',direction='inbound')
        view=self.view()
        self.assertEqual(view['stage'],'Conversation started')
        self.assertFalse(view['stage_manual'])
        self.assertEqual(view['attention'][0]['reason'],'Thanks')
        self.assertEqual(view['latest_date'],'2026-09-20T10:30:00+00:00')
        self.assertEqual(view['attention'][0]['at'],workflow.event_time('2026-09-20T10:30:00+00:00'))
        self.change(action='stage',stage='Connected')
        self.assertEqual(self.view()['stage'],'Connected')
        self.assertTrue(self.view()['stage_manual'])
        self.assertEqual(workflow.event_time('Sep 20'),0)

    def test_new_inbox_reply_groups_old_history_without_binding_identity(self):
        self.lead('Old outgoing',day='2026-09-22T09:00:00',direction='outbound')
        with memory.connect() as db:
            db.execute('INSERT INTO inbox_previews VALUES (?,?)',('alex',json.dumps(dict(key='alex',name='Alex Morgan',preview='Alex: Thanks not interested',direction='inbound',date='2026-09-22',observed_at=9999999999,opted_out=True,inbox_rank=3))))
            db.execute('INSERT INTO inbox_previews VALUES (?,?)',('other',json.dumps(dict(key='other',name='Other Person',preview='You: Hello',direction='outbound',date='2026-09-22',observed_at=9999999999,inbox_rank=4))))
        rows=memory.relationship_contacts()
        self.assertEqual(len(rows),2)
        alex=next(c for c in rows if c['url']==URL)
        self.assertEqual(alex['status'],'dnc')
        self.assertEqual(workflow.latest_message(alex)['text'],'Alex: Thanks not interested')
        self.assertNotIn('alex',alex.get('preview_keys',[]))
        self.assertTrue(next(c for c in rows if c['name']=='Other Person')['preview_only'])

    def test_promise_uses_message_date_and_needs_confirmation(self):
        self.lead()
        view=self.view();p=view['promises'][0]
        self.assertEqual(p['suggested_date'],'2026-02-01')
        self.assertFalse(any(a['kind']=='promise' for a in view['attention']))
        r=self.change(action='promise',id=p['id'],status='confirmed',date='2026-02-03')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.get_json()['promises'][0]['due'],'2026-02-03')
        self.assertTrue(any(a['kind']=='promise' for a in self.view()['attention']))
        self.change(action='promise',id=p['id'],status='done')
        self.assertFalse(any(a['kind']=='promise' for a in self.view()['attention']))

    def test_unknown_date_never_uses_today(self):
        c=self.lead(day='')
        self.assertEqual(workflow.promise_suggestions(c)[0]['suggested_date'],'')
        self.assertEqual(self.change(action='promise',id=self.view()['promises'][0]['id'],status='confirmed',date='bad').status_code,400)

    def test_next_month_clamps_day_and_dismissal_persists(self):
        self.lead('Contact me next month',direction='inbound')
        p=self.view()['promises'][0];self.assertEqual(p['suggested_date'],'2026-02-28')
        self.change(action='promise',id=p['id'],status='dismissed')
        self.lead('Contact me next month',direction='inbound')
        self.assertEqual(self.view()['promises'][0]['status'],'dismissed')

    def test_stage_manual_choice_survives_new_observation(self):
        self.lead()
        self.assertEqual(self.view()['stage'],'Conversation started')
        self.assertIsNone(self.view()['stage_suggestion'])
        self.change(action='stage',stage='Qualified')
        self.lead('Hello again',direction='inbound')
        self.assertEqual(self.view()['stage'],'Qualified')
        self.assertIsNone(self.view()['stage_suggestion'])
        self.assertEqual(self.change(action='stage',stage='Made up').status_code,400)

    def test_handled_reply_is_not_a_sending_override(self):
        memory.observe(URL,'Alex Morgan',[],preview=dict(preview='Alex: Hello',preview_direction='inbound',preview_date='2026-09-15'))
        self.assertTrue(self.view()['reply_pending'])
        self.change(action='handled')
        self.assertFalse(self.view()['reply_pending'])
        self.assertEqual(memory.outreach_state(URL,'Alex Morgan'),'replied')
        memory.observe(URL,'Alex Morgan',[],preview=dict(preview='Alex: Another question',preview_direction='inbound',preview_date='2026-09-16'))
        self.assertTrue(self.view()['reply_pending'])

    def test_snooze_hides_attention_not_reply_protection(self):
        self.lead('Hello',direction='inbound')
        self.change(action='snooze',date='2099-01-01')
        self.assertEqual(self.view()['attention'],[])
        self.assertTrue(memory.blocked(URL))
        self.change(action='unsnooze')
        self.assertTrue(self.view()['attention'])

    def test_preview_workflow_follows_verified_capture(self):
        with memory.connect() as db:
            db.execute('INSERT INTO inbox_previews VALUES (?,?)',('alex',json.dumps(dict(key='alex',name='Alex Morgan',preview='Alex: Hello',direction='inbound'))))
        self.client.post('/api/memory/workflow',json=dict(url='preview:alex',action='stage',stage='Opportunity'))
        memory.observe(URL,'Alex Morgan',[],preview=dict(preview_keys=['alex']))
        self.assertEqual(self.view()['stage'],'Opportunity')

    def data(self):
        return dict(names='Alex Morgan',urls=URL,openers=[['Hi [Name]','A second message']],followups=[['Checking back, [Name]']],sequence_mode=True,followup_only=False)

    def test_review_exact_preview_and_changes_invalidate_it(self):
        data=self.data();r=self.client.post('/api/memory/review',json=data).get_json()
        self.assertEqual(r['rows'][0]['messages'],['Hi Alex','A second message'])
        data['review_id']=r['review_id'];self.assertEqual(len(workflow.validate_review(data)),1)
        data['openers']=[['Changed']]
        with self.assertRaises(ValueError): workflow.validate_review(data)

    def test_new_reply_invalidates_approved_batch(self):
        data=self.data();data['review_id']=self.client.post('/api/memory/review',json=data).get_json()['review_id']
        self.lead('Thanks',direction='inbound')
        with self.assertRaises(ValueError):workflow.validate_review(data)
        r=workflow.review_rows(data)[0]
        self.assertFalse(r['eligible']);self.assertEqual(r['messages'],[]);self.assertEqual(r['status'],'replied')

    def test_no_followup_never_falls_back_to_opener(self):
        self.lead('Hi Alex')
        data=self.data();data['followups']=[]
        r=workflow.review_rows(data)[0]
        self.assertEqual(r['status'],'no_reply');self.assertFalse(r['eligible']);self.assertEqual(r['messages'],[])

    def test_duplicate_recipient_only_first_eligible_and_expiry(self):
        data=self.data();data.update(names='Alex Morgan\nAlex Morgan',urls=URL+'\n'+URL)
        r=self.client.post('/api/memory/review',json=data).get_json()
        self.assertEqual(r['eligible'],1);self.assertFalse(r['rows'][1]['eligible'])
        data['review_id']=r['review_id']
        with patch('workflow.time.time',return_value=9999999999):
            with self.assertRaises(ValueError):workflow.validate_review(data)

    def test_start_requires_review_without_launching_browser(self):
        data=self.data();data.update(min_wait=0,max_wait=1,seq_gap_min=0,seq_gap_max=1,pre_send_wait=0,daily_cap=0)
        with patch.object(app,'automation_thread',None),patch.object(app,'scrape_thread',None),patch.object(app,'webdriver') as browser:
            response=self.client.post('/start',json=data)
            self.assertEqual(response.status_code,409);browser.Chrome.assert_not_called()

if __name__=='__main__':unittest.main()
