import unittest

from tools.bilibili_raw.comment_ranks import latest,ranking,with_context


def row(n,likes,**kw):
    return dict(dict(bvid="BV1",rpid=str(n),likes=likes,observed_at="2026-12-09T18:00:00+08:00",
                     published_at="2026-12-02T12:00:00+08:00",text=str(n),root_id=None,parent_id=None),**kw)


class RankTests(unittest.TestCase):
    def test_latest_like_can_be_lower(self):
        a=row(1,900)
        b=row(1,2,observed_at="2026-12-09T11:00:00Z")
        result=ranking(latest([b,a,row(2,7),row(3,None)]).values())
        self.assertEqual([x["rpid"] for x in result],["2","1"])

    def test_ties_and_short_lists(self):
        result=ranking([row(i,0) for i in range(13,0,-1)])
        self.assertEqual(len(result),10)
        self.assertEqual(result[-1]["rpid"],"10")
        self.assertEqual(result[-1]["like_rank"],1)
        self.assertEqual(result[-1]["same_likes_beyond_limit"],3)
        self.assertEqual(len(ranking([row(1,3)])),1)

    def test_nested_context_does_not_cross_videos(self):
        child=row(3,22,root_id="1",parent_id="2")
        lookup=latest([row(1,1),row(2,7,bvid="BV2"),child])
        item=with_context(child,lookup)
        self.assertEqual(item["root"]["text"],"1")
        self.assertIsNone(item["parent"])
        self.assertEqual(item["missing_context"],["parent"])
        self.assertEqual(item["text"],"3")
