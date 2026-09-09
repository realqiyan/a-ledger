"""Detached accounting simulation using the journal's canonical calculation rules.

Callers supply one complete effective transaction per root, explicit ordering and
stable lot identities. Persisted history, correction targeting and reservation
state remain the responsibility of Ledger.journal and Ledger.queries.
"""

from .domain.projection import AccountingProjection, ReplayTransaction
from .journal.calculation import replay as calculate_projection

__all__ = ['AccountingProjection', 'ReplayTransaction', 'calculate_projection']
