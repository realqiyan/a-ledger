"""Explicit accounting command builders for public-interface tests."""

from a_ledger.journal import (
    CommandKey, JournalBatch, LotPolicy, Post, PostingInput, SourceIdentity, TransactionInput,
)


def facts(quantity=10, amount=1000, *, day="2026-08-01", fee=0):
    policy = LotPolicy("OPEN" if quantity > 0 else "CLOSE", fee, "FLOOR", "FLOOR", "REMAINING", False)
    return TransactionInput("TRADE", day, f"{day}T10:00:00+08:00", (
        PostingInput("security", "stock", amount, "ETF", quantity, lot=policy),
        PostingInput("fee", "fee", fee), PostingInput("cash", "cash", -amount-fee),
    ))


def batch(key, *actions):
    return JournalBatch("p", CommandKey("test", key), actions)


def post(key="buy", value=None):
    return Post(key, SourceIdentity("broker", key), value or facts())
