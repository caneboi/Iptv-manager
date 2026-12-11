import unittest
import gzip
import io
from unittest.mock import patch
from engine import match_epg, evaluate_epg_sources
from engine import parse, group, playlist
class EngineTests(unittest.TestCase):
    def test_parse(self):
        rows=list(parse('#EXTM3U\n#EXTINF:-1 tvg-id="a" tvg-logo="logo",Name, HD\nhttps://example.org/a\n',{"name":"test","greek":True}))
        self.assertEqual(rows[0]["name"],"Name, HD")
        self.assertTrue(rows[0]["greek"])
        self.assertIn("https://example.org/a",playlist(rows))
    def test_selection(self):
        def row(id,height,greek=False,status="ok"):
            return dict(id=id,name=id,height=height,greek=greek,status=status,fps=25,bitrate=0)
        groups=group([row("a",720,True),row("b",720),row("c",1080),row("c",2160),row("d",0,True,"unverified")],{"minimum_height":1080,"keep_greek_below_minimum":True})
        self.assertEqual([g["primary"]["height"] if g["primary"] else None for g in groups],[720,None,2160,None])
        self.assertEqual(len(groups[2]["variants"]),2)
    def test_epg_compressed_and_candidate_isolation(self):
        guide = b'<tv><channel id="guide-alpha"><display-name>Alpha</display-name></channel><programme channel="guide-alpha" start="20990101000000 +0000" stop="20990102000000 +0000"><title>Test</title></programme></tv>'
        rows = [dict(id="AlphaTV.gr", name="Alpha", greek=True, height=1080)]
        url = "https://example.org/guide.xml.gz"
        with patch("engine.urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(gzip.compress(guide))):
            evaluate_epg_sources(rows, [{"url":url,"name":"fixture"}])
            self.assertNotIn("epg_id", rows[0])
            self.assertEqual(match_epg(rows, url), url)
            self.assertEqual(rows[0]["epg_id"], "guide-alpha")
    def test_epg_unavailable_preserves_existing_id(self):
        rows = [dict(id="AlphaTV.gr", name="Alpha", greek=True, height=1080, epg_id="existing")]
        with patch("engine.urllib.request.urlopen", side_effect=OSError("fixture failure")):
            self.assertEqual(match_epg(rows, "https://example.org/guide"), "")
            evaluate_epg_sources(rows, [{"url":"https://example.org/guide"}])
        self.assertEqual(rows[0]["epg_id"], "existing")
if __name__=="__main__":
    unittest.main()
