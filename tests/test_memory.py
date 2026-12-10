import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import memory
import app

URL='https://www.linkedin.com/messaging/thread/example/'
class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=memory.DB;memory.DB=Path(self.tmp.name)/'test.sqlite3'
        with memory.connect() as db: db.execute("INSERT INTO settings VALUES ('token','test-token')")
        self.thread_patch=patch('memory.threading.Thread')
        self.thread_patch.start()
        self.client=app.app.test_client()
    def tearDown(self):
        self.thread_patch.stop()
        memory.DB=self.old;self.tmp.cleanup()
    def test_reply_survives_stale_observation(self):
        memory.observe(URL,'Riya',[dict(sender='Riya',text='Hello',direction='inbound')])
        memory.observe(URL,'Riya',[dict(sender='Me',text='Hi',direction='outbound')])
        self.assertTrue(memory.blocked(URL))

    def test_sync_large_queue_acknowledges_bounded_batches(self):
        items=[dict(id=str(i),kind='inbox_preview',preview_key=str(i),name='Person '+str(i),preview='Hello',direction='inbound') for i in range(23)]
        accepted=[]
        while items:
            response=self.client.post('/api/memory/sync',json=dict(items=items),headers={'X-Sidekick-Token':'test-token'})
            self.assertEqual(response.status_code,200)
            batch=response.get_json()['accepted']
            self.assertGreater(len(batch),0)
            self.assertLessEqual(len(batch),10)
            accepted.extend(batch)
            items=[item for item in items if item['id'] not in batch]
        self.assertEqual(len(set(accepted)),23)
        with memory.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM inbox_previews').fetchone()[0],23)
    def test_optout_survives_restart_and_stale_import(self):
        memory.observe(URL,'Riya',[dict(text='Please stop messaging',direction='inbound')])
        memory.observe(URL,'Riya',[])
        self.assertEqual(memory.all_contacts()[0]['status'],'dnc')
    def test_manual_name_survives_scrape(self):
        memory.update(URL,dict(name='Riya Yadav'))
        memory.observe(URL,'Wrong',[])
        self.assertEqual(memory.all_contacts()[0]['name'],'Riya Yadav')
    def test_profile_alias_blocks(self):
        profile='https://www.linkedin.com/in/riya/'
        memory.observe(URL,'Riya',[dict(text='unsubscribe',direction='inbound')],profile)
        self.assertTrue(memory.blocked(profile))
    def test_unknown_direction_blocks(self):
        memory.observe(URL,'Riya',[dict(text='Hello',direction='unknown')])
        self.assertTrue(memory.blocked(URL))
    def test_outbound_due_default(self):
        c=memory.observe(URL,'Riya',[dict(text='Hello',direction='outbound')])
        self.assertEqual(c['status'],'no_reply');self.assertGreater(c['due'],0)
    def test_unread_preview_blocks_without_transcript_or_fake_date(self):
        c=memory.observe(URL,'Riya',[],preview=dict(preview='Riya: Hi',preview_direction='inbound',unread=True,preview_date='2026-09-15'))
        self.assertEqual(c['status'],'replied')
        self.assertTrue(c['unread'])
        self.assertEqual(c['messages'],[])
        self.assertFalse(c.get('sent_dates'))
        memory.observe(URL,'Riya',[],preview=dict(preview='You: Hi Riya',preview_direction='outbound'))
        self.assertEqual(memory.all_contacts()[0]['status'],'replied')
    def test_outreach_send_records_first_date_and_three_day_reminder(self):
        memory.remember(URL,'Riya')
        with patch('memory.time.time',return_value=1800000000):memory.mark_sent(URL)
        first=memory.all_contacts()[0]
        self.assertEqual(first['due'],1800000000+3*86400)
        with patch('memory.time.time',return_value=1800086400):memory.mark_sent(URL)
        self.assertEqual(memory.all_contacts()[0]['first_sent'],first['first_sent'])
    def test_dated_history_keeps_first_send_and_latest_reminder(self):
        c=memory.observe(URL,'Riya',[dict(text='Hi Riya',direction='outbound',date='2026-09-01T10:00:00+00:00'),dict(text='Checking in',direction='outbound',date='2026-09-04T10:00:00+00:00')])
        self.assertEqual(c['first_sent_date'],'2026-09-01')
        self.assertEqual(c['due'],c['last_sent']+3*86400)
    def test_outreach_seed_accepts_verified_full_name(self):
        memory.remember(URL, 'Mikey')
        c=memory.observe(URL, 'Mikey Odoi Mensah', [], preview={'name_source':'verified_header'})
        self.assertEqual(c['name'], 'Mikey Odoi Mensah')
        self.assertFalse(c.get('manual_name', False))
        c=memory.observe(URL, 'Mikey', [])
        self.assertEqual(c['name'], 'Mikey Odoi Mensah')

    def test_generic_inbox_never_merges_people(self):
        memory.observe(URL,'Mikey',[],source_url='https://www.linkedin.com/messaging/')
        memory.observe('https://www.linkedin.com/messaging/thread/another/','Riya',[],source_url='https://www.linkedin.com/messaging/')
        self.assertEqual(len(memory.all_contacts()),2)
        self.assertTrue(all('https://www.linkedin.com/messaging/' not in c.get('aliases',[]) for c in memory.all_contacts()))

    def test_confirmed_send_records_message_and_thread_alias(self):
        compose='https://www.linkedin.com/messaging/compose/?recipient=ACoTest'
        memory.remember(compose,'Mikey')
        memory.mark_sent(compose,text='Hi Mikey, lovely to be connected.',name='Mikey Odoi Mensah',source_url=URL)
        c=memory.all_contacts()[0]
        self.assertEqual(c['name'],'Mikey Odoi Mensah')
        self.assertEqual(c['messages'][0]['text'],'Hi Mikey, lovely to be connected.')
        self.assertEqual(c['messages'][0]['direction'],'outbound')
        self.assertEqual(c['delivery'],'sent')
        self.assertIn(URL,c['aliases'])
        first=c['first_sent']
        memory.observe(URL,'Mikey Odoi Mensah',[],preview={'preview':'Mikey Odoi: I work in Pharma.', 'preview_direction':'inbound', 'unread':True})
        records=memory.all_contacts()
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['status'],'replied')
        self.assertEqual(records[0]['due'],0)
        self.assertEqual(records[0]['first_sent'],first)
        self.assertEqual(len(records[0]['messages']),1)
        self.assertFalse(records[0]['summary_pending'])

    def test_preview_match_metadata_roundtrip(self):
        memory.observe(URL,'Mikey Odoi Mensah',[],preview={'preview_keys':['Mikey Odoi Mensah|/avatar.jpg'],'preview_names':['Mikey Odoi']})
        response=self.client.post('/api/memory/sync',json={'items':[]},headers={'X-Sidekick-Token':'test-token'})
        self.assertEqual(response.status_code,200)
        target=response.get_json()['targets'][0]
        self.assertEqual(target['preview_keys'],['Mikey Odoi Mensah|/avatar.jpg'])
        self.assertEqual(target['preview_names'],['Mikey Odoi'])

    def test_legacy_name_repair_preserves_explicit_corrections(self):
        import json
        with memory.connect() as db:
            db.execute('INSERT INTO contacts VALUES (?,?)',(URL,json.dumps(dict(url=URL,name='Mikey',observed_name='Mikey Odoi Mensah',manual_name=True,last_sent=100,status='no_reply'))))
        self.assertEqual(memory.repair_outreach_names(),1)
        memory.update(URL,{'name':'Mikey'})
        self.assertEqual(memory.repair_outreach_names(),0)
        self.assertEqual(memory.all_contacts()[0]['name'],'Mikey')

    def test_unlinked_previews_sync_after_reset_and_deduplicate(self):
        response=self.client.post('/api/memory/reset',json={'confirm':'RESET'})
        generation=response.get_json()['generation']
        item=dict(id='preview-one',kind='inbox_preview',preview_key='Jessica|avatar',name='Jessica Pacheco',preview='You: Hi Jessica',direction='outbound',unread=False,dateLabel='Sep 16')
        for _ in range(2):
            response=self.client.post('/api/memory/sync',json={'generation':generation,'items':[item]},headers={'X-Sidekick-Token':'test-token'})
            self.assertEqual(response.get_json()['accepted'],['preview-one'])
        listed=self.client.get('/api/memory').get_json()
        self.assertEqual(len(listed['previews']),1)
        self.assertEqual(listed['previews'][0]['name'],'Jessica Pacheco')
        self.assertEqual(len(listed['contacts']),1)
        self.assertTrue(listed['contacts'][0]['preview_only'])
        self.client.post('/api/memory/reset',json={'confirm':'RESET'})
        self.assertEqual(self.client.get('/api/memory').get_json()['previews'],[])
        stale=self.client.post('/api/memory/sync',json={'generation':generation,'items':[item]},headers={'X-Sidekick-Token':'test-token'}).get_json()
        self.assertTrue(stale['reset_required'])

    def test_preview_reply_is_selectable_and_blocks_unlinked_lead(self):
        item=dict(id='lateef',kind='inbox_preview',preview_key='lateef-key',name='LATEEF AHMED',preview='LATEEF: R u in Dubai',direction='inbound')
        self.client.post('/api/memory/sync',json={'items':[item]},headers={'X-Sidekick-Token':'test-token'})
        listed=self.client.get('/api/memory').get_json()
        self.assertEqual(listed['contacts'][0]['status'],'replied')
        self.assertTrue(listed['contacts'][0]['preview_only'])
        detail=self.client.get('/api/memory/detail',query_string={'url':'preview:lateef-key'}).get_json()
        self.assertEqual(detail['messages'],[])
        self.assertEqual(memory.outreach_state(URL,'LATEEF AHMED'),'replied')
        self.assertEqual(memory.outreach_state(URL,'Lateef'),'needs_check')
        self.assertEqual(memory.outreach_state(URL,'Another Person'),'new')
        item.update(preview='You: Yes I am',direction='outbound')
        self.client.post('/api/memory/sync',json={'items':[item]},headers={'X-Sidekick-Token':'test-token'})
        self.assertEqual(memory.outreach_state(URL,'LATEEF AHMED'),'replied')
        self.assertEqual(self.client.get('/api/memory').get_json()['contacts'][0]['status'],'replied')

    def test_captured_reply_replaces_preview_and_keeps_optout(self):
        item=dict(id='p',kind='inbox_preview',preview_key='p',name='Riya',preview='Riya: do not contact',direction='inbound')
        self.client.post('/api/memory/sync',json={'items':[item]},headers={'X-Sidekick-Token':'test-token'})
        capture=dict(id='capture',url=URL,name='Riya',preview_key='p',preview='Riya: Hello',preview_direction='inbound',messages=[dict(sender='Riya',text='Hello',direction='inbound')],history_coverage='partial',capture_note='More may exist')
        self.client.post('/api/memory/sync',json={'items':[capture]},headers={'X-Sidekick-Token':'test-token'})
        saved=self.client.get('/api/memory').get_json()
        self.assertEqual(saved['previews'],[])
        self.assertEqual(saved['contacts'][0]['status'],'dnc')
        self.assertEqual(saved['contacts'][0]['message_count'],1)
        self.assertEqual(saved['contacts'][0]['history_coverage'],'partial')
        self.assertTrue(memory.blocked(URL))

    def test_reply_protection_survives_different_url_and_short_sender(self):
        memory.observe(URL,'LATEEF AHMED',[dict(sender='LATEEF',text='R u in Dubai')])
        self.assertEqual(memory.outreach_state('https://www.linkedin.com/in/lateef/','LATEEF AHMED'),'replied')
        self.assertTrue(memory.blocked(URL))

    def test_unrecognized_sender_is_never_assumed_to_be_me(self):
        memory.observe(URL,'Riya',[dict(sender='Another Person',text='Hello')])
        self.assertEqual(memory.outreach_state(URL,'Riya'),'needs_check')

    def test_recorded_outbound_cannot_be_routed_to_opener(self):
        memory.observe(URL,'Riya',[dict(sender='You',text='Hi Riya',direction='outbound')])
        self.assertEqual(memory.outreach_state(URL,'Riya'),'no_reply')
        memory.observe(URL,'Riya',[])
        self.assertEqual(memory.outreach_state(URL,'Riya'),'no_reply')

    def test_all_38_loaded_rows_survive_sync_and_repeat(self):
        items=[dict(id=str(i),kind='inbox_preview',preview_key=f'Person {i}|avatar',name=f'Person {i}',preview=f'You: Hello {i}',direction='outbound',unread=False) for i in range(38)]
        for _ in range(2):
            pending=list(items)
            while pending:
                result=self.client.post('/api/memory/sync',json={'items':pending},headers={'X-Sidekick-Token':'test-token'}).get_json()
                self.assertTrue(result['accepted'])
                pending=[item for item in pending if item['id'] not in result['accepted']]
        saved=self.client.get('/api/memory').get_json()
        self.assertEqual(len(saved['previews']),38)
        self.assertEqual(len({p['name'] for p in saved['previews']}),38)
        self.assertEqual(len(saved['contacts']),38)
        self.assertTrue(all(c['preview_only'] for c in saved['contacts']))

    def test_blank_manual_name_cannot_erase_observed_name(self):
        memory.update(URL,{'name':''})
        item=dict(id='linked',url=URL,name='',manual_name=True,observed_name='Mikey Odoi Mensah',preview='Mikey Odoi: Hi',preview_direction='inbound')
        response=self.client.post('/api/memory/sync',json={'items':[item]},headers={'X-Sidekick-Token':'test-token'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(memory.all_contacts()[0]['name'],'Mikey Odoi Mensah')

    def test_idempotent_observation(self):
        for _ in range(3):memory.observe(URL,'Riya',[])
        self.assertEqual(len(memory.all_contacts()),1)
    def test_extension_requires_pairing(self):
        r=self.client.post('/api/memory/sync',json={},headers={'Origin':'chrome-extension://abc'})
        self.assertEqual(r.status_code,401)
    def test_cross_origin_rejected(self):
        self.assertEqual(self.client.get('/api/memory',headers={'Origin':'https://evil.example'}).status_code,403)
    def test_export_formula_escape(self):
        memory.update(URL,dict(name='=1+1'))
        self.assertIn("'=1+1",self.client.get('/api/memory/export').text)
    def test_invalid_url(self):
        self.assertEqual(self.client.post('/api/memory/contact',json={'url':'https://evil.example','name':'X'}).status_code,400)
    def test_reset_keeps_live_worker(self):
        class Worker:
            def is_alive(self):return True
        with patch.object(app,'automation_thread',Worker()):
            self.assertEqual(self.client.post('/reset').status_code,409)
            self.assertTrue(app.stop_event.is_set())
        app.stop_event.clear()
    def test_full_name_match(self):
        self.assertFalse(app._names_match_simple('Riya Yadav','Riya Sharma'))
        self.assertTrue(app._names_match_simple('Riya Yadav','RIYA YADAV'))
    def test_original_screens(self):
        html=self.client.get('/').text
        for name in ('setup','messages','library','controls','leads','scraper','dashboard','followups'):
            self.assertIn('id="view-'+name+'"',html)
if __name__=='__main__':unittest.main()
