import unittest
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
if __name__=="__main__":
    unittest.main()
