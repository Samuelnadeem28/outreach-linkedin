import json
import unittest
from unittest.mock import patch
import app
import sending_reader


class OutreachSafetyTests(unittest.TestCase):
    def test_recipient_names_match_handles_reversed_and_short_names(self):
        self.assertTrue(app._recipient_names_match("TAREK", "Aya Tarek"))
        self.assertTrue(app._recipient_names_match("Harsh", "Harshal Babarao Bhale"))
        self.assertTrue(app._recipient_names_match("Imtiaz", "Imtiaz Ahmed"))
        self.assertFalse(app._recipient_names_match("Wrong Person", "James Conway"))
        self.assertFalse(app._recipient_names_match("Imtiaz", "Samuel Nadeem"))

    def test_speaker_role_never_assumes_unknown_or_lead_is_me(self):
        self.assertEqual(
            app._speaker_role("Aya Tarek", lead_name="TAREK", header_name="Aya Tarek", own_name="Samuel Nadeem"),
            "lead",
        )
        self.assertEqual(
            app._speaker_role("Samuel Nadeem", lead_name="TAREK", header_name="Aya Tarek", own_name="Samuel Nadeem"),
            "me",
        )
        self.assertEqual(
            app._speaker_role("You", lead_name="Imtiaz", header_name="Imtiaz Ahmed", own_name=""),
            "me",
        )
        # Empty or unrecognized sender must be 'unknown', NEVER 'me'
        self.assertEqual(
            app._speaker_role("", lead_name="Imtiaz", header_name="Imtiaz Ahmed", own_name="Samuel Nadeem"),
            "unknown",
        )
        self.assertEqual(
            app._speaker_role("Random Sender", lead_name="Imtiaz", header_name="Imtiaz Ahmed", own_name="Samuel Nadeem"),
            "unknown",
        )

    def test_ai_classify_state_labels_speakers_truthfully_and_includes_reactions(self):
        captured_prompts = []

        def fake_gemini(prompt, timeout=25):
            captured_prompts.append(prompt)
            return json.dumps({"state": "replied", "reason": "Lead reacted with thumbs up"})

        transcript = [
            {"sender": "Samuel Nadeem", "text": "Hi Harsh, quick question.", "time": "Oct 10"},
            {"sender": "", "text": "Looking forward!", "reactions": ["Harsh reacted with thumbs up"]},
        ]
        with patch.object(app, "_gemini_generate", side_effect=fake_gemini):
            state, reason = app.ai_classify_state(
                "Harsh", transcript, False, header_name="Harshal Babarao Bhale", own_name="Samuel Nadeem"
            )
        self.assertEqual(state, "replied")
        prompt = captured_prompts[0]
        self.assertIn("ME (Samuel Nadeem): Hi Harsh, quick question.", prompt)
        self.assertIn("PARTICIPANT (sender='unknown'): Looking forward! [REACTIONS: Harsh reacted with thumbs up]", prompt)
        self.assertNotIn("ME (the outreacher): Looking forward!", prompt)

    def test_ai_classify_state_supports_existing_convo(self):
        with patch.object(app, "_gemini_generate", return_value='{"state":"existing_convo","reason":"Lead initiated the conversation"}'):
            state, reason = app.ai_classify_state(
                "TAREK",
                [{"sender": "Aya Tarek", "text": "Hey Samuel, wanted to ask about Dubai"}],
                True,
                header_name="Aya Tarek",
                own_name="Samuel Nadeem",
            )
        self.assertEqual(state, "existing_convo")
        self.assertIn("Lead initiated", reason)

    def test_clean_header_candidate_strips_remove_view_and_status(self):
        self.assertEqual(app._clean_header_candidate("Remove Imtiaz Ahmed"), "Imtiaz Ahmed")
        self.assertEqual(app._clean_header_candidate("View Harsh's profile"), "Harsh")
        self.assertEqual(app._clean_header_candidate("Aya Tarek\nStatus is offline"), "Aya Tarek")


if __name__ == "__main__":
    unittest.main()
