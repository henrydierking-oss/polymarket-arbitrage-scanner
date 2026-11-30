import unittest
from decimal import Decimal as D
from copy import deepcopy

from polyarb.core import (dec, decode_array, get_pair, valid_market, parse_levels,
                          timestamp_secs, freshness, levels_cost, price_pair)


def fixture():
    m = {'id':'1','conditionId':'condition1','question':'Test yes or no?',
         'outcomes':'["Yes","No"]','clobTokenIds':'["yes", "no"]',
         'active':True, 'closed':False, 'enableOrderBook':True,
         'events':[{'slug':'test-event'}]}
    y = {'asset_id':'yes','market':'condition1','timestamp':'1790000000',
         'asks':[{'price':'0.44','size':'5'}, {'price':'0.46','size':'15'}]}
    n = {'asset_id':'no','market':'condition1','timestamp':'1790000000',
         'asks':[{'price':'0.49','size':'20'}]}
    return m,y,n


class CoreTests(unittest.TestCase):
    def test_decimal_rejects_invalid_values(self):
        for raw in [None, True, 'NaN','Infinity','-Infinity','garbage',{}]:
            self.assertIsNone(dec(raw))
    def test_parse_arrays(self):
        self.assertEqual(decode_array('["yes", "no"]'),['yes','no'])
        self.assertEqual(decode_array('bad'),[])
    def test_binary_tokens_reversed(self):
        self.assertEqual(get_pair({'outcomes':'["No","Yes"]','clobTokenIds':'["N","Y"]'}),('Y','N'))
    def test_binary_tokens_refuses_nonbinary_or_duplicate(self):
        for m in [{'outcomes':'["A","B"]','clobTokenIds':'["A","B"]'},
                  {'outcomes':'["Yes","No"]','clobTokenIds':'["X","X"]'},
                  {'outcomes':'["Yes"]','clobTokenIds':'["Y"]'}]:
            self.assertIsNone(get_pair(m))
    def test_market_rejects_closed_restricted_unorderable(self):
        m,_,_ = fixture()
        self.assertTrue(valid_market(m))
        for key,val in [('active',False),('closed',True),('restricted',True),
                        ('archived',True),('enableOrderBook',False),('acceptingOrders',False)]:
            bad=dict(m,**{key:val})
            self.assertFalse(valid_market(bad),key)
    def test_asks_aggregates_and_sorts(self):
        book={'asks':[{'price':'0.6','size':'3'}, {'price':'0.4','size':'1'},
                      {'price':'0.4','size':'2'}, {'price':'NaN','size':'50'},
                      {'price':'0.7','size':'-2'}, {}, 'oops']}
        self.assertEqual(parse_levels(book),[(D('0.4'),D('3')),(D('0.6'),D('3'))])
    def test_bids_reverse_sort(self):
        self.assertEqual(parse_levels({'bids':[{'price':'0.2','size':'1'},
                                                  {'price':'0.7','size':'2'}]},'bids'),
                         [(D('0.7'),D('2')),(D('0.2'),D('1'))])
    def test_cost_walks_depth_and_fees_per_level(self):
        c, fees, avg = levels_cost([(D('.4'),D('2')),(D('.6'),D('2'))],D('3'),D('.07'))
        self.assertEqual(c, D('1.4'))
        self.assertEqual(fees,D('0.0504'))
        self.assertEqual(avg,c/D('3'))
    def test_insufficient_depth(self):
        self.assertIsNone(levels_cost([(D('.4'),D('2'))],D('3'),D('.07')))
    def test_milliseconds_timestamp(self):
        self.assertEqual(timestamp_secs('1790000000000'),D('1790000000'))
    def test_seconds_timestamp(self):
        self.assertEqual(timestamp_secs('1790000000'),D('1790000000'))
    def test_freshness_stale(self):
        _,y,n=fixture()
        self.assertEqual(freshness(y,n,captured_at=D('1790000120'),max_age_secs=D('60'),max_skew_secs=D('10')),'stale_book')
    def test_freshness_skew(self):
        _,y,n=fixture(); n['timestamp']='1790000020'
        self.assertEqual(freshness(y,n,captured_at=D('1790000020'),max_age_secs=D('60'),max_skew_secs=D('10')),'book_timestamp_skew')
    def test_missing_timestamp_rejected(self):
        _,y,n=fixture(); y.pop('timestamp')
        self.assertEqual(freshness(y,n,captured_at=D('1790000000'),max_age_secs=D('60'),max_skew_secs=D('10')),'missing_timestamp')
    def test_future_book_rejected(self):
        _,y,n=fixture()
        self.assertEqual(freshness(y,n,captured_at=D('1789999970'),max_age_secs=D('60'),max_skew_secs=D('10')),'future_timestamp')
    def test_profit_case(self):
        m,y,n=fixture()
        q, reason = price_pair(m,y,n,shares=D('10'),fee_rate=D('.07'),buffer_rate=D('.01'))
        self.assertEqual(reason,'ok')
        self.assertEqual(q.premium_cost,D('9.40'))
        self.assertGreater(q.theoretical_edge,D('0'))
        self.assertIn('test-event',q.url)
    def test_loss_case(self):
        m,y,n=fixture(); y['asks']=[{'price':'.6','size':'30'}]
        q,_=price_pair(m,y,n,shares=D('10'),fee_rate=D('.07'),buffer_rate=D('.01'))
        self.assertLess(q.theoretical_edge,D('0'))
    def test_order_minimum_rejected(self):
        m,y,n=fixture()
        y['min_order_size']='20'
        self.assertEqual(price_pair(m,y,n,shares=D('10'),fee_rate=D('.07'),buffer_rate=D('.01'))[1], 'below_min_order_size')
    def test_market_minimum_rejected(self):
        m,y,n=fixture()
        m['orderMinSize']=11
        self.assertEqual(price_pair(m,y,n,shares=D('10'),fee_rate=D('.07'),buffer_rate=D('.01'))[1], 'below_min_order_size')

    def test_token_mismatch_rejected(self):
        m,y,n=fixture(); n['asset_id']='wrong'
        self.assertEqual(price_pair(m,y,n,shares=D('10'),fee_rate=D('0'),buffer_rate=D('0'))[1], 'token_mismatch')
    def test_condition_mismatch_rejected(self):
        m,y,n=fixture(); n['market']='wrong'
        self.assertEqual(price_pair(m,y,n,shares=D('10'),fee_rate=D('0'),buffer_rate=D('0'))[1], 'condition_mismatch')
    def test_zero_ask_rejected(self):
        m,y,n=fixture(); y['asks']=[{'price':'0','size':'5'}]
        self.assertEqual(price_pair(m,y,n,shares=D('10'),fee_rate=D('0'),buffer_rate=D('0'))[1], 'empty_asks')
    def test_negative_no_deep_market(self):
        m,y,n=fixture(); n['asks']=[{'price':'.3','size':'2'}]
        self.assertEqual(price_pair(m,y,n,shares=D('10'),fee_rate=D('0'),buffer_rate=D('0'))[1], 'insufficient_depth')

if __name__=='__main__':unittest.main()
