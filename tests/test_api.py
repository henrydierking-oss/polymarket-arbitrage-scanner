import unittest
from unittest.mock import Mock
from polyarb.api import PublicClient, DataAPIError, BOOKS_URL

class FakeResp:
    def __init__(self,status=200,data=None,headers=None):
        self.status_code=status
        self._data=data
        self.headers=headers or {}
    def raise_for_status(self):
        if self.status_code>=400:
            import requests
            raise requests.HTTPError(str(self.status_code))
    def json(self):return self._data

class APITests(unittest.TestCase):
    def test_market_pagination(self):
        s=Mock(); s.headers={}; s.get.side_effect=[FakeResp(data=[{'id':i} for i in range(100)]),FakeResp(data=[{'id':101}])]
        cli=PublicClient(session=s,delay=0,sleeper=lambda _:None)
        result=cli.markets(150)
        self.assertEqual(len(result),101)
        self.assertEqual(s.get.call_count,2)
    def test_books_post_is_read_only(self):
        s=Mock(); s.headers={}; s.post.return_value=FakeResp(data=[{'asset_id':'B','asks':[]},{'asset_id':'A','asks':[]}])
        cli=PublicClient(session=s,delay=0,sleeper=lambda _:None)
        books=cli.books(['A','B'])
        self.assertEqual(set(books),{'A','B'})
        self.assertEqual(s.post.call_args.args[0],BOOKS_URL)
        self.assertEqual(s.post.call_args.kwargs['json'],[{'token_id':'A'},{'token_id':'B'}])
    def test_duplicate_book_rejected(self):
        s=Mock(); s.headers={}; s.post.return_value=FakeResp(data=[{'asset_id':'A'},{'asset_id':'A'}])
        with self.assertRaises(DataAPIError):
            PublicClient(session=s,delay=0,sleeper=lambda _:None).books(['A'])
    def test_too_many_tokens_rejected(self):
        with self.assertRaises(ValueError):
            PublicClient(delay=0,sleeper=lambda _:None).books(['x']*101)
    def test_retries_on_rate_limit(self):
        s=Mock();s.headers={};s.get.side_effect=[FakeResp(status=429,headers={'Retry-After':'1'}),FakeResp(data=[])]
        waits=[]
        cli=PublicClient(session=s,delay=0,sleeper=waits.append,retries=1)
        self.assertEqual(cli.markets(1),[])
        self.assertEqual(s.get.call_count,2)
        self.assertIn(1.0,waits)
    def test_fail_closed_after_retries(self):
        s=Mock();s.headers={};s.get.return_value=FakeResp(status=503)
        cli=PublicClient(session=s,delay=0,sleeper=lambda _:None,retries=1)
        with self.assertRaises(DataAPIError):cli.markets(1)
    def test_never_calls_trading_endpoint(self):
        s=Mock();s.headers={}
        cli=PublicClient(session=s,delay=0,sleeper=lambda _:None)
        with self.assertRaises(DataAPIError):cli._request('POST','https://clob.polymarket.com/order',json={})
        self.assertFalse(s.post.called)

if __name__=='__main__':unittest.main()
